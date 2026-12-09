"""Household breakdown of a period: who bears which expense, and what is left.

docs/SPEC.md section 4.4. Fixed expenses (paid and still to pay) are split by
the household prorata (``prorata.py``), variable expenses in equal shares; an
expense concerning a single member is entirely theirs. Like the prorata, the
breakdown is read from the ledger only: rows of the period that are not
reversed, filtered by type, so transfer legs, opening balances and reversals
never count.

Every amount is split by ``allocate`` (cents, ``ROUND_HALF_UP``, no cent lost),
expense by expense: the members' shares always add up to the totals.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import QuerySet

from budget.models import HouseholdMember, Transaction, TransactionType
from budget.services.prorata import (
    ONE,
    ZERO,
    HouseholdProrata,
    allocate,
    concerned_members,
    household_prorata,
    member_incomes,
)
from budget.services.recurring import _resolve_period, active_recurring_expenses


def fixed_share(
    amount: Decimal, members: Iterable[HouseholdMember], prorata: HouseholdProrata
) -> dict[HouseholdMember, Decimal]:
    """Split a fixed expense between the members it concerns, by the prorata.

    The prorata's weights are kept for the concerned members only: a single
    member bears it all, the whole household shares it by the full prorata.
    If none of them has a weight (no income among them), they share equally.
    """
    payers = concerned_members(members, list(prorata.weights))
    weights = {member: prorata.weights[member] for member in payers}
    if not any(weights.values()):
        weights = dict.fromkeys(payers, ONE)
    return allocate(amount, weights)


def variable_share(
    amount: Decimal, members: Iterable[HouseholdMember], household: list[HouseholdMember]
) -> dict[HouseholdMember, Decimal]:
    """Split a variable expense in equal shares between the members it concerns."""
    return allocate(amount, dict.fromkeys(concerned_members(members, household), ONE))


@dataclass(frozen=True)
class MemberBreakdown:
    """One member's line of the "Répartition du foyer" table (docs/SPEC.md 5.1)."""

    member: HouseholdMember
    income: Decimal
    prorata: Decimal
    fixed_share: Decimal
    variable_share: Decimal

    @property
    def remaining_to_live(self) -> Decimal:
        """Income of the period minus this member's fixed and variable shares."""
        return self.income - self.fixed_share - self.variable_share


@dataclass(frozen=True)
class HouseholdBreakdown:
    """Totals of a period and their breakdown per active member.

    Expense totals are positive amounts (what was spent), as on the dashboard.
    ``prorata`` says where the fixed shares come from (``source_period``,
    ``is_fallback``): incomes are always those of ``period`` itself.
    """

    period: str
    prorata: HouseholdProrata
    income_total: Decimal
    fixed_paid: Decimal
    fixed_remaining: Decimal
    variable_total: Decimal
    members: tuple[MemberBreakdown, ...]

    @property
    def fixed_total(self) -> Decimal:
        """Fixed expenses of the period: paid + still to pay."""
        return self.fixed_paid + self.fixed_remaining


def _counted(transaction_type: str, period: str) -> QuerySet[Transaction]:
    """Rows of a type on a period that are not reversed, with their members."""
    return Transaction.objects.filter(
        transaction_type=transaction_type, period=period, reversal__isnull=True
    ).prefetch_related("members")


def _add(totals: dict[HouseholdMember, Decimal], shares: dict[HouseholdMember, Decimal]) -> None:
    """Add each member's share of one expense to their running total."""
    for member, share in shares.items():
        totals[member] += share


def household_breakdown(period: str | None = None) -> HouseholdBreakdown:
    """Return the incomes, expenses and shares of each active member on a period.

    Fixed expenses paid are every ``EXPENSE_FIXED`` row of the period, with or
    without a linked charge (money actually spent); fixed expenses still to
    pay are the usual amounts of the charges due and not paid
    (``active_recurring_expenses``). Each expense is split between the members
    it concerns: its active members, or the whole household if none.

    A malformed period raises ``ValidationError``; ``None`` is the current month.
    """
    period = _resolve_period(period)
    prorata = household_prorata(period)
    household = list(prorata.weights)
    incomes = member_incomes(period)
    fixed = dict.fromkeys(household, ZERO)
    variable = dict.fromkeys(household, ZERO)

    paid_rows = list(_counted(TransactionType.EXPENSE_FIXED, period))
    variable_rows = list(_counted(TransactionType.EXPENSE_VARIABLE, period))
    unpaid_charges = list(
        active_recurring_expenses(period).filter(is_paid=False).prefetch_related("members")
    )

    for row in paid_rows:
        _add(fixed, fixed_share(-row.amount, row.members.all(), prorata))
    for charge in unpaid_charges:
        _add(fixed, fixed_share(charge.amount, charge.members.all(), prorata))
    for row in variable_rows:
        _add(variable, variable_share(-row.amount, row.members.all(), household))

    percentages = prorata.percentages
    return HouseholdBreakdown(
        period=period,
        prorata=prorata,
        income_total=sum(
            _counted(TransactionType.INCOME, period).values_list("amount", flat=True), ZERO
        ),
        fixed_paid=sum((-row.amount for row in paid_rows), ZERO),
        fixed_remaining=sum((charge.amount for charge in unpaid_charges), ZERO),
        variable_total=sum((-row.amount for row in variable_rows), ZERO),
        members=tuple(
            MemberBreakdown(
                member=member,
                income=incomes[member],
                prorata=percentages[member],
                fixed_share=fixed[member],
                variable_share=variable[member],
            )
            for member in household
        ),
    )
