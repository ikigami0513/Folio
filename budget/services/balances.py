"""Read services of the ledger: balances computed from ``Transaction``.

No model stores a balance (docs/SPEC.md section 4.1): every figure is the sum of
ledger rows, computed by the database when asked. These functions only read;
they never write and need no ``transaction.atomic()``.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.db.models import DecimalField, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.functions import Coalesce

from budget.models import BankAccount, HouseholdMember, Transaction
from budget.services.analytics import fixed_share
from budget.services.prorata import HouseholdProrata, household_prorata
from budget.services.recurring import (
    _resolve_period,
    active_recurring_expenses,
    fixed_payments,
)

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


class _CentsField(DecimalField):
    """Output field of balance sums: rounds the value read back to the cent.

    SQLite stores decimals as floats. Django rounds a plain column to its
    ``decimal_places``, but not an expression (SUM, COALESCE, subquery), which
    comes back with 15 significant digits: ``Decimal("-0.300000000000000")``.
    Equal in value, but wrong on screen and against the ROUND_HALF_UP rule.
    """

    def from_db_value(self, value: Any, expression: Any, connection: Any) -> Decimal | None:
        if value is None:
            return None
        return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _cents() -> _CentsField:
    """A fresh output field per expression: Django binds a field to its expression."""
    return _CentsField(max_digits=10, decimal_places=2)


def _sum_amounts(queryset: QuerySet[Any]) -> Decimal:
    """Sum the ``amount`` column of a queryset, rounded to the cent, ``0.00`` if empty.

    One expression for every total of this module, so each one gets the same
    ``Coalesce`` (never ``None``) and the same rounding of SQLite's float sums.
    """
    return queryset.aggregate(
        total=Coalesce(Sum("amount"), ZERO, output_field=_cents())
    )["total"]


def current_balance(account: BankAccount) -> Decimal:
    """Return the balance of an account: the sum of all its ledger rows.

    Every type counts (opening balance, incomes, expenses, transfer legs,
    reversals): a reversed row and its reversal cancel out, so no row needs to
    be excluded. An account without any row has a balance of ``0.00``, never
    ``None``.
    """
    return _sum_amounts(Transaction.objects.filter(account=account))


def with_running_balance(
    queryset: QuerySet[Transaction] | None = None,
) -> QuerySet[Transaction]:
    """Annotate each row with ``running_balance``: its account's balance after it.

    Rows of an account are ordered by ``date`` then ``id``, so an entry dated in
    the past but recorded later lands at its date, not at the end. The sum is a
    correlated subquery over the whole account, not a window function: SQL
    applies WHERE before windows, so a list filtered by period, type or category
    would lose the earlier rows and show wrong balances. Filters added to the
    returned queryset (the admin's changelist filters) never change the figures.
    """
    if queryset is None:
        queryset = Transaction.objects.all()
    rows_up_to_this_one = Transaction.objects.filter(
        Q(date__lt=OuterRef("date")) | Q(date=OuterRef("date"), id__lte=OuterRef("id")),
        account=OuterRef("account"),
    )
    running_total = (
        rows_up_to_this_one.order_by()
        .values("account")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    return queryset.annotate(
        running_balance=Subquery(running_total, output_field=_cents())
    )


@dataclass(frozen=True)
class AccountProvisioning:
    """Provisioning status of one account for one period (docs/SPEC.md section 4.5).

    Only the figures read from the database are stored; the others are
    derived, so they can never disagree with them. ``member_fixed_share``
    splits ``fixed_total`` between the active members (docs/SPEC.md 4.4): what
    each one should put on the account for its fixed charges of the period.
    """

    account: BankAccount
    period: str
    current_balance: Decimal
    fixed_paid: Decimal
    fixed_remaining: Decimal
    member_fixed_share: dict[HouseholdMember, Decimal]

    @property
    def fixed_total(self) -> Decimal:
        """Fixed charges of the period on this account: paid (actual amounts) + remaining."""
        return self.fixed_paid + self.fixed_remaining

    @property
    def projected_balance(self) -> Decimal:
        """Balance once every remaining charge of the period is debited."""
        return self.current_balance - self.fixed_remaining

    @property
    def shortfall(self) -> Decimal:
        """Amount to transfer to the account so it covers its remaining charges."""
        return max(ZERO, self.fixed_remaining - self.current_balance)

    @property
    def has_warning(self) -> bool:
        """True when the balance does not cover the remaining charges (equality is enough)."""
        return self.current_balance < self.fixed_remaining


def _account_provisioning(
    account: BankAccount, period: str, prorata: HouseholdProrata
) -> AccountProvisioning:
    """Build the status of one account from a validated period and its prorata.

    Payments and unpaid charges are read once, with their members: the same
    rows give the totals and their split, so the members' shares always add up
    to ``fixed_total``. Amounts are summed in Python over column values, which
    Django already rounds to the cent.
    """
    payments = list(
        fixed_payments(period).filter(account=account).prefetch_related("members")
    )
    unpaid = list(
        active_recurring_expenses(period)
        .filter(account=account, is_paid=False)
        .prefetch_related("members")
    )
    charges = [(-payment.amount, payment.members.all()) for payment in payments]
    charges += [(charge.amount, charge.members.all()) for charge in unpaid]
    shares = dict.fromkeys(prorata.weights, ZERO)
    for amount, members in charges:
        for member, share in fixed_share(amount, members, prorata).items():
            shares[member] += share
    return AccountProvisioning(
        account=account,
        period=period,
        current_balance=current_balance(account),
        fixed_paid=sum((-payment.amount for payment in payments), ZERO),
        fixed_remaining=sum((charge.amount for charge in unpaid), ZERO),
        member_fixed_share=shares,
    )


def account_provisioning(
    account: BankAccount, period: str | None = None
) -> AccountProvisioning:
    """Compare an account's current balance with its fixed charges left to pay.

    ``current_balance`` is the balance now, whatever the period: the alert says
    whether the money on the account today covers what remains to be debited.
    ``fixed_paid`` sums the payments of charges debited from this account on
    the period (``fixed_payments``: not reversed), as a positive amount; a fixed
    expense entered without a linked charge is not planned, so it is ignored.
    ``fixed_remaining`` sums the usual amount of the charges due on the period
    from this account and not paid yet. ``member_fixed_share`` splits their
    total by the household prorata of the period (``analytics.fixed_share``).

    A malformed period raises ``ValidationError``; ``None`` is the current month.
    """
    period = _resolve_period(period)
    return _account_provisioning(account, period, household_prorata(period))


def provisioning_by_account(period: str | None = None) -> list[AccountProvisioning]:
    """Return the provisioning status of every active account on a period.

    The prorata is computed once for all accounts, then three small queries
    per account (plus their members): a household has a handful of accounts,
    so a per-account loop stays readable.
    """
    period = _resolve_period(period)
    prorata = household_prorata(period)
    return [
        _account_provisioning(account, period, prorata)
        for account in BankAccount.objects.filter(is_active=True)
    ]
