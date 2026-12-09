"""Write services of the ledger (roadmap step 5): manual entry of incomes and expenses.

Services are the only path the admin and the dashboard use to write the ledger:
these tests check what they store and what they refuse, row by row.
"""
import uuid
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from budget.models import (
    AMOUNT_NOT_POSITIVE_MESSAGE,
    ExpenseCategory,
    HouseholdMember,
    IncomeType,
    Transaction,
    TransactionType,
)
from budget.services.transactions import (
    ALREADY_REVERSED_MESSAGE,
    ENTRY_TYPE_NOT_ALLOWED_MESSAGE,
    OPENING_BALANCE_EXISTS_MESSAGE,
    REVERSAL_NOT_SAVED_MESSAGE,
    REVERSAL_OF_REVERSAL_MESSAGE,
    create_opening_balance,
    create_transaction,
    reverse_transaction,
)
from budget.tests.factories import make_account, make_member, make_transaction


class CreateTransactionTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()

    def create(self, **overrides: object) -> Transaction:
        fields: dict[str, object] = {
            "account": self.account,
            "transaction_type": TransactionType.EXPENSE_VARIABLE,
            "amount": Decimal("42.50"),
            "date": date(2026, 12, 8),
            "label": "Courses fictives",
        }
        fields.update(overrides)
        return create_transaction(**fields)

    def assertRejected(self, message: str, **overrides: object) -> None:
        with self.assertRaises(ValidationError) as ctx:
            self.create(**overrides)
        self.assertIn(message, ctx.exception.messages)
        self.assertFalse(Transaction.objects.exists())

    def test_sign_applied_by_type(self) -> None:
        cases = [
            (TransactionType.INCOME, "1800.00", "1800.00"),
            (TransactionType.EXPENSE_FIXED, "600.00", "-600.00"),
            (TransactionType.EXPENSE_VARIABLE, "42.50", "-42.50"),
        ]
        for transaction_type, typed, stored in cases:
            with self.subTest(transaction_type=transaction_type):
                tx = self.create(transaction_type=transaction_type, amount=Decimal(typed))
                self.assertEqual(Transaction.objects.get(pk=tx.pk).amount, Decimal(stored))

    def test_fields_and_members_stored(self) -> None:
        alice = make_member("alice", first_name="Alice")
        bob = make_member("bob", first_name="Bob")
        category = ExpenseCategory.objects.create(name="Alimentation")
        tx = self.create(category=category, members=[alice, bob], notes="Note fictive")
        stored = Transaction.objects.get(pk=tx.pk)
        self.assertEqual(stored.period, "2026-12")
        self.assertEqual(stored.category, category)
        self.assertEqual(stored.notes, "Note fictive")
        self.assertQuerySetEqual(stored.members.all(), [alice, bob], ordered=False)

    def test_income_with_explicit_period(self) -> None:
        income_type = IncomeType.objects.create(name="Salaire")
        tx = self.create(
            transaction_type=TransactionType.INCOME,
            amount=Decimal("1800.00"),
            date=date(2026, 12, 30),
            period="2027-01",
            income_type=income_type,
        )
        stored = Transaction.objects.get(pk=tx.pk)
        self.assertEqual(stored.period, "2027-01")
        self.assertEqual(stored.income_type, income_type)

    def test_non_positive_amount_rejected(self) -> None:
        for transaction_type in (TransactionType.INCOME, TransactionType.EXPENSE_VARIABLE):
            for typed in ("0.00", "-42.50"):
                with self.subTest(transaction_type=transaction_type, amount=typed):
                    self.assertRejected(
                        AMOUNT_NOT_POSITIVE_MESSAGE,
                        transaction_type=transaction_type,
                        amount=Decimal(typed),
                    )

    def test_dedicated_types_rejected(self) -> None:
        for transaction_type in (
            TransactionType.OPENING_BALANCE,
            TransactionType.INTERNAL_TRANSFER,
            TransactionType.REVERSAL,
            "UNKNOWN",
        ):
            with self.subTest(transaction_type=transaction_type):
                self.assertRejected(
                    ENTRY_TYPE_NOT_ALLOWED_MESSAGE, transaction_type=transaction_type
                )

    def test_row_rolled_back_when_members_fail(self) -> None:
        """The row is inserted before its members: a failing member write must undo it."""
        unsaved = HouseholdMember(user=get_user_model()(username="fantome"))
        with self.assertRaises(ValueError):
            self.create(members=[unsaved])
        self.assertFalse(Transaction.objects.exists())


class ReverseTransactionTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()
        self.original = make_transaction(
            self.account, date=date(2026, 12, 8), amount=Decimal("-42.50")
        )

    def assertRejected(self, message: str, tx: Transaction) -> None:
        count = Transaction.objects.count()
        with self.assertRaises(ValidationError) as ctx:
            reverse_transaction(tx)
        self.assertIn(message, ctx.exception.messages)
        self.assertEqual(Transaction.objects.count(), count)

    def make_transfer_legs(self) -> tuple[Transaction, Transaction]:
        group = uuid.uuid4()
        savings = make_account(name="Épargne fictive")
        fields = {
            "transaction_type": TransactionType.INTERNAL_TRANSFER,
            "transfer_group_id": group,
            "label": "Virement fictif",
        }
        debit = make_transaction(self.account, amount=Decimal("-100.00"), **fields)
        credit = make_transaction(savings, amount=Decimal("100.00"), **fields)
        return debit, credit

    def test_reversal_cancels_original_in_its_period(self) -> None:
        [reversal] = reverse_transaction(self.original, date=date(2027, 1, 5))
        stored = Transaction.objects.get(pk=reversal.pk)
        self.assertEqual(stored.transaction_type, TransactionType.REVERSAL)
        self.assertEqual(stored.amount, Decimal("42.50"))
        self.assertEqual(stored.account, self.account)
        self.assertEqual(stored.date, date(2027, 1, 5))
        self.assertEqual(stored.period, "2026-12")
        self.assertEqual(stored.label, "Annulation : Courses fictives")
        self.assertEqual(stored.reversed_transaction, self.original)
        self.assertIsNone(stored.transfer_group_id)
        self.assertFalse(stored.members.exists())

    def test_default_date_is_today_and_label_can_be_given(self) -> None:
        [reversal] = reverse_transaction(self.original, label="Erreur de saisie")
        self.assertEqual(reversal.date, timezone.localdate())
        self.assertEqual(reversal.label, "Erreur de saisie")

    def test_long_label_truncated(self) -> None:
        original = make_transaction(self.account, label="x" * 200)
        [reversal] = reverse_transaction(original)
        self.assertEqual(len(reversal.label), 200)
        self.assertTrue(reversal.label.startswith("Annulation : "))

    def test_already_reversed_rejected(self) -> None:
        stale = Transaction.objects.get(pk=self.original.pk)
        reverse_transaction(self.original)
        self.assertRejected(ALREADY_REVERSED_MESSAGE, stale)

    def test_reversal_cannot_be_reversed(self) -> None:
        [reversal] = reverse_transaction(self.original)
        self.assertRejected(REVERSAL_OF_REVERSAL_MESSAGE, reversal)

    def test_unsaved_transaction_rejected(self) -> None:
        unsaved = Transaction(account=self.account, amount=Decimal("-1.00"))
        self.assertRejected(REVERSAL_NOT_SAVED_MESSAGE, unsaved)

    def test_transfer_both_legs_reversed(self) -> None:
        debit, credit = self.make_transfer_legs()
        reversals = reverse_transaction(credit)
        self.assertEqual(
            {(r.reversed_transaction_id, r.account_id, r.amount) for r in reversals},
            {
                (debit.pk, debit.account_id, Decimal("100.00")),
                (credit.pk, credit.account_id, Decimal("-100.00")),
            },
        )

    def test_transfer_leg_of_reversed_group_rejected(self) -> None:
        debit, credit = self.make_transfer_legs()
        reverse_transaction(debit)
        self.assertRejected(ALREADY_REVERSED_MESSAGE, credit)


class CreateOpeningBalanceTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()

    def create(self, amount: str, account: object = None) -> Transaction:
        return create_opening_balance(
            account=account or self.account, amount=Decimal(amount), date=date(2026, 12, 1)
        )

    def test_any_sign_accepted(self) -> None:
        for amount in ("-150.00", "0.00", "2500.00"):
            with self.subTest(amount=amount):
                account = make_account(name=f"Compte {amount}")
                tx = self.create(amount, account=account)
                stored = Transaction.objects.get(pk=tx.pk)
                self.assertEqual(stored.amount, Decimal(amount))
                self.assertEqual(stored.transaction_type, TransactionType.OPENING_BALANCE)
                self.assertEqual(stored.period, "2026-12")
                self.assertEqual(stored.label, "Solde initial")

    def test_second_opening_balance_rejected(self) -> None:
        self.create("100.00")
        with self.assertRaises(ValidationError) as ctx:
            self.create("200.00")
        self.assertIn(OPENING_BALANCE_EXISTS_MESSAGE, ctx.exception.messages)
        self.assertEqual(Transaction.objects.count(), 1)

    def test_other_account_not_blocked(self) -> None:
        self.create("100.00")
        self.create("200.00", account=make_account(name="Autre compte"))
        self.assertEqual(Transaction.objects.count(), 2)

    def test_reversed_then_recreated_accepted(self) -> None:
        first = self.create("100.00")
        reverse_transaction(first)
        second = self.create("250.00")
        self.assertEqual(
            Transaction.objects.filter(
                account=self.account,
                transaction_type=TransactionType.OPENING_BALANCE,
                reversal__isnull=True,
            ).get(),
            second,
        )
        self.assertEqual(
            sum(t.amount for t in Transaction.objects.filter(account=self.account)),
            Decimal("250.00"),
        )
