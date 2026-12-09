"""Fixed charges, payment part of axis 4 (docs/SPEC.md section 6): due charges and payments.

A charge is "paid" when the ledger holds a non-reversed ``EXPENSE_FIXED`` row
linked to it on the period: nothing is stored on the charge itself. These
tests check what ``pay_recurring_expense`` writes and refuses, and what the
read functions see afterwards.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from budget.models import (
    AMOUNT_NOT_POSITIVE_MESSAGE,
    RecurringExpense,
    Transaction,
    TransactionType,
)
from budget.services.balances import current_balance
from budget.services.recurring import (
    RECURRING_ALREADY_PAID_MESSAGE,
    RECURRING_NOT_DUE_MESSAGE,
    active_recurring_expenses,
    current_period,
    is_paid,
    pay_recurring_expense,
)
from budget.services.transactions import reverse_transaction
from budget.tests.factories import (
    make_account,
    make_member,
    make_recurring_expense,
    make_transaction,
)
from common.validators import PERIOD_FORMAT_MESSAGE


class ActiveRecurringExpensesTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()

    def due_labels(self, period: str | None = None) -> set[str]:
        return {expense.label for expense in active_recurring_expenses(period)}

    def test_charge_without_dates_is_due_every_period(self) -> None:
        make_recurring_expense(self.account)
        self.assertEqual(self.due_labels("2020-01"), {"Loyer fictif"})
        self.assertEqual(self.due_labels("2030-12"), {"Loyer fictif"})

    def test_start_date_counts_by_month(self) -> None:
        make_recurring_expense(self.account, start_date=date(2026, 12, 15))
        self.assertEqual(self.due_labels("2026-11"), set())
        self.assertEqual(self.due_labels("2026-12"), {"Loyer fictif"})

    def test_end_date_counts_by_month(self) -> None:
        make_recurring_expense(self.account, end_date=date(2027, 2, 1))
        self.assertEqual(self.due_labels("2027-02"), {"Loyer fictif"})
        self.assertEqual(self.due_labels("2027-03"), set())

    def test_inactive_charge_ignored(self) -> None:
        make_recurring_expense(self.account, is_active=False)
        self.assertEqual(self.due_labels("2026-12"), set())

    def test_default_period_is_current_month(self) -> None:
        today = timezone.localdate()
        make_recurring_expense(self.account, start_date=today, end_date=today)
        self.assertEqual(current_period(), today.strftime("%Y-%m"))
        self.assertEqual(self.due_labels(), {"Loyer fictif"})

    def test_malformed_period_rejected(self) -> None:
        for period in ("2026-13", "26-12", "2026-12\n"):
            with self.subTest(period=period):
                with self.assertRaises(ValidationError) as ctx:
                    active_recurring_expenses(period)
                self.assertIn(PERIOD_FORMAT_MESSAGE, ctx.exception.messages)


class PaidStatusTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()
        self.rent = make_recurring_expense(self.account)
        self.internet = make_recurring_expense(
            self.account, label="Box fictive", amount=Decimal("30.00")
        )

    def paid_status(self, period: str) -> dict[str, bool]:
        return {e.label: e.is_paid for e in active_recurring_expenses(period)}

    def test_unpaid_by_default(self) -> None:
        self.assertEqual(
            self.paid_status("2026-12"), {"Loyer fictif": False, "Box fictive": False}
        )
        self.assertFalse(is_paid(self.rent, "2026-12"))

    def test_payment_marks_only_its_charge_and_period(self) -> None:
        pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        self.assertEqual(
            self.paid_status("2026-12"), {"Loyer fictif": True, "Box fictive": False}
        )
        self.assertEqual(
            self.paid_status("2027-01"), {"Loyer fictif": False, "Box fictive": False}
        )
        self.assertTrue(is_paid(self.rent, "2026-12"))

    def test_reversed_payment_no_longer_counts(self) -> None:
        payment = pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        reverse_transaction(payment)
        self.assertFalse(is_paid(self.rent, "2026-12"))
        self.assertFalse(self.paid_status("2026-12")["Loyer fictif"])

    def test_linked_variable_expense_does_not_count(self) -> None:
        make_transaction(self.account, recurring_expense=self.rent)
        self.assertFalse(is_paid(self.rent, "2026-12"))


class PayRecurringExpenseTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()
        self.alice = make_member("alice_fictive")
        self.bob = make_member("bob_fictif")
        self.rent = make_recurring_expense(self.account, members=[self.alice, self.bob])

    def assertRejected(
        self,
        message: str,
        expense: RecurringExpense | None = None,
        **kwargs: object,
    ) -> None:
        """The payment is refused with ``message`` and no ledger row is written."""
        count = Transaction.objects.count()
        with self.assertRaises(ValidationError) as ctx:
            pay_recurring_expense(expense or self.rent, **kwargs)
        self.assertIn(message, ctx.exception.messages)
        self.assertEqual(Transaction.objects.count(), count)

    def test_payment_copies_the_charge(self) -> None:
        tx = pay_recurring_expense(self.rent, date=date(2026, 12, 5), notes="Note fictive")
        stored = Transaction.objects.get(pk=tx.pk)
        self.assertEqual(stored.transaction_type, TransactionType.EXPENSE_FIXED)
        self.assertEqual(stored.amount, Decimal("-600.00"))
        self.assertEqual(stored.account, self.account)
        self.assertEqual(stored.category, self.rent.category)
        self.assertEqual(stored.label, "Loyer fictif")
        self.assertEqual(stored.recurring_expense, self.rent)
        self.assertEqual(stored.date, date(2026, 12, 5))
        self.assertEqual(stored.period, "2026-12")
        self.assertEqual(stored.notes, "Note fictive")
        self.assertEqual(set(stored.members.all()), {self.alice, self.bob})
        self.assertEqual(str(current_balance(self.account)), "-600.00")

    def test_override_amount_for_this_month_only(self) -> None:
        tx = pay_recurring_expense(
            self.rent, date=date(2026, 12, 5), amount=Decimal("612.40")
        )
        self.assertEqual(tx.amount, Decimal("-612.40"))
        self.assertEqual(
            RecurringExpense.objects.get(pk=self.rent.pk).amount, Decimal("600.00")
        )

    def test_zero_or_negative_override_rejected(self) -> None:
        for amount in (Decimal("0.00"), Decimal("-600.00")):
            with self.subTest(amount=amount):
                self.assertRejected(
                    AMOUNT_NOT_POSITIVE_MESSAGE, amount=amount, date=date(2026, 12, 5)
                )

    def test_default_date_is_today_and_period_its_month(self) -> None:
        tx = pay_recurring_expense(self.rent)
        today = timezone.localdate()
        self.assertEqual(tx.date, today)
        self.assertEqual(tx.period, today.strftime("%Y-%m"))

    def test_late_payment_imputed_on_given_period(self) -> None:
        tx = pay_recurring_expense(self.rent, period="2026-12", date=date(2027, 1, 2))
        self.assertEqual(tx.period, "2026-12")
        self.assertTrue(is_paid(self.rent, "2026-12"))
        self.assertFalse(is_paid(self.rent, "2027-01"))

    def test_double_payment_rejected(self) -> None:
        pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        self.assertRejected(RECURRING_ALREADY_PAID_MESSAGE, date=date(2026, 12, 20))

    def test_next_period_can_be_paid(self) -> None:
        pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        pay_recurring_expense(self.rent, date=date(2027, 1, 5))
        self.assertEqual(self.rent.transactions.count(), 2)

    def test_payment_possible_again_after_reversal(self) -> None:
        first = pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        reverse_transaction(first)
        second = pay_recurring_expense(
            self.rent, date=date(2026, 12, 20), amount=Decimal("580.00")
        )
        self.assertNotEqual(second.pk, first.pk)
        self.assertTrue(is_paid(self.rent, "2026-12"))
        self.assertEqual(str(current_balance(self.account)), "-580.00")

    def test_charge_not_due_rejected(self) -> None:
        not_due = [
            make_recurring_expense(self.account, label="Inactive", is_active=False),
            make_recurring_expense(
                self.account, label="Terminée", end_date=date(2026, 11, 30)
            ),
            make_recurring_expense(
                self.account, label="Future", start_date=date(2027, 1, 1)
            ),
        ]
        for expense in not_due:
            with self.subTest(expense=expense.label):
                self.assertRejected(
                    RECURRING_NOT_DUE_MESSAGE, expense=expense, date=date(2026, 12, 5)
                )

    def test_malformed_period_rejected(self) -> None:
        self.assertRejected(PERIOD_FORMAT_MESSAGE, period="2026-13")
