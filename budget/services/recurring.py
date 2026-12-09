"""Services of fixed charges: which charges apply to a period, and which are paid.

A ``RecurringExpense`` is a catalogue entry, not a movement of money: paying it
inserts an ``EXPENSE_FIXED`` ledger row linked to the charge (docs/SPEC.md
section 4.2). "Paid" is therefore never stored on the charge: it is read from
the ledger, so reversing the payment makes the charge payable again, with no
flag to reset.
"""
import calendar
import datetime
import logging
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from budget.models import (
    AMOUNT_NOT_POSITIVE_MESSAGE,
    RecurringExpense,
    Transaction,
    TransactionType,
)
from budget.services.transactions import _insert
from common.validators import validate_period

logger = logging.getLogger(__name__)

RECURRING_NOT_DUE_MESSAGE = (
    "Cette charge fixe n'est pas due sur cette période : elle est désactivée "
    "ou hors de ses dates de début et de fin."
)
RECURRING_ALREADY_PAID_MESSAGE = (
    "Cette charge fixe est déjà pointée sur cette période : annulez le pointage "
    "par une contre-passation avant de la pointer de nouveau."
)


def current_period() -> str:
    """Return the current calendar month as ``YYYY-MM``, in the project's time zone."""
    return timezone.localdate().strftime("%Y-%m")


def _resolve_period(period: str | None) -> str:
    """Default to the current month, then validate the format.

    A malformed period raises ``ValidationError`` (French message) instead of
    silently matching nothing and reporting every charge as unpaid.
    """
    period = period or current_period()
    validate_period(period)
    return period


def _period_bounds(period: str) -> tuple[datetime.date, datetime.date]:
    """Return the first and last day of a validated ``YYYY-MM`` period."""
    year, month = int(period[:4]), int(period[5:])
    last_day = calendar.monthrange(year, month)[1]
    return datetime.date(year, month, 1), datetime.date(year, month, last_day)


def fixed_payments(period: str | None = None) -> QuerySet[Transaction]:
    """Return the payments of fixed charges on a period that are not reversed.

    A payment is an ``EXPENSE_FIXED`` row linked to a charge, imputed on the
    period (its ``period``, not the month of its ``date``). A reversed payment
    no longer counts: its reversal cancels it, so the charge is unpaid again.
    """
    period = _resolve_period(period)
    return Transaction.objects.filter(
        transaction_type=TransactionType.EXPENSE_FIXED,
        recurring_expense__isnull=False,
        period=period,
        reversal__isnull=True,
    )


def is_paid(recurring_expense: RecurringExpense, period: str | None = None) -> bool:
    """Tell whether a charge has a payment on the period that is not reversed."""
    return fixed_payments(period).filter(recurring_expense=recurring_expense).exists()


def active_recurring_expenses(period: str | None = None) -> QuerySet[RecurringExpense]:
    """Return the charges due on a period, each annotated with ``is_paid``.

    A charge is due if it is active and the period lies between the months of
    its ``start_date`` and ``end_date`` (each optional): a charge starting on
    the 15th is due for that whole month. Compared by month, not by day, since
    a period is a month: the date range overlaps the month.

    ``is_paid`` is computed by the database in the same query (``Exists``), so
    the dashboard and the alerts list the charges without one query per charge.
    """
    period = _resolve_period(period)
    first_day, last_day = _period_bounds(period)
    payment = fixed_payments(period).filter(recurring_expense=OuterRef("pk"))
    return RecurringExpense.objects.filter(
        Q(start_date__isnull=True) | Q(start_date__lte=last_day),
        Q(end_date__isnull=True) | Q(end_date__gte=first_day),
        is_active=True,
    ).annotate(is_paid=Exists(payment))


def pay_recurring_expense(
    recurring_expense: RecurringExpense,
    *,
    period: str | None = None,
    amount: Decimal | None = None,
    date: datetime.date | None = None,
    notes: str = "",
) -> Transaction:
    """Record the payment of a fixed charge on a period, and return the ledger row.

    Inserts an ``EXPENSE_FIXED`` row copying the charge's account, category,
    members and label. ``amount`` replaces the usual amount for this month only
    (a bill that varied); like every entry, it is typed positive and refused if
    zero or negative, never flipped. ``date`` defaults to today and ``period``
    to the month of ``date``, as for any transaction; give ``period`` to impute a
    late payment on the month it belongs to.

    Refused if the charge is not due on the period (inactive, outside its
    dates) or is already paid on it. Both checks read the database inside the
    atomic block, where ``transaction_mode = "IMMEDIATE"`` already holds the
    write lock: two concurrent payments (two tabs, a double click) run one after
    the other, and the second one sees the first.

    Raises ``ValidationError`` with a French message, displayable as-is.
    """
    if amount is not None and amount <= 0:
        raise ValidationError(AMOUNT_NOT_POSITIVE_MESSAGE)
    payment_date = date or timezone.localdate()
    period = _resolve_period(period or payment_date.strftime("%Y-%m"))
    paid_amount = recurring_expense.amount if amount is None else amount
    with db_transaction.atomic():
        if not active_recurring_expenses(period).filter(pk=recurring_expense.pk).exists():
            raise ValidationError(RECURRING_NOT_DUE_MESSAGE)
        if is_paid(recurring_expense, period):
            raise ValidationError(RECURRING_ALREADY_PAID_MESSAGE)
        tx = _insert(
            account_id=recurring_expense.account_id,
            transaction_type=TransactionType.EXPENSE_FIXED,
            amount=-paid_amount,
            date=payment_date,
            period=period,
            label=recurring_expense.label,
            category_id=recurring_expense.category_id,
            recurring_expense=recurring_expense,
            notes=notes,
            members=list(recurring_expense.members.all()),
        )
    logger.info(
        "Recurring expense %s paid on %s by transaction %s (%s)",
        recurring_expense.pk,
        period,
        tx.pk,
        -paid_amount,
    )
    return tx
