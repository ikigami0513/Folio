"""Read services of the ledger: balances computed from ``Transaction``.

No model stores a balance (docs/SPEC.md section 4.1): every figure is the sum of
ledger rows, computed by the database when asked. These functions only read;
they never write and need no ``transaction.atomic()``.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.db.models import DecimalField, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.functions import Coalesce

from budget.models import BankAccount, Transaction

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


def current_balance(account: BankAccount) -> Decimal:
    """Return the balance of an account: the sum of all its ledger rows.

    Every type counts (opening balance, incomes, expenses, transfer legs,
    reversals): a reversed row and its reversal cancel out, so no row needs to
    be excluded. An account without any row has a balance of ``0.00``, never
    ``None``.
    """
    return Transaction.objects.filter(account=account).aggregate(
        total=Coalesce(Sum("amount"), ZERO, output_field=_cents())
    )["total"]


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
