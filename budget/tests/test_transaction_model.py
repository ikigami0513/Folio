"""Period and sign rules of the ledger (roadmap step 3).

Rows are inserted with ``objects.create()``, the path the services use: since
``save()`` runs ``full_clean()``, each rule answers with its French message.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.db.models import QuerySet
from django.test import TestCase

from budget.models import (
    EXPENSE_NOT_NEGATIVE_MESSAGE,
    INCOME_NOT_POSITIVE_MESSAGE,
    REVERSAL_ACCOUNT_MESSAGE,
    REVERSAL_AMOUNT_MESSAGE,
    REVERSAL_PERIOD_MESSAGE,
    REVERSAL_TARGET_MISSING_MESSAGE,
    REVERSAL_TARGET_UNEXPECTED_MESSAGE,
    TRANSFER_ZERO_MESSAGE,
    BankAccount,
    Transaction,
    TransactionType,
)
from budget.tests.factories import make_account, make_transaction
from common.validators import PERIOD_FORMAT_MESSAGE


class LedgerTestCase(TestCase):
    def setUp(self) -> None:
        self.account = make_account()

    def assertRejected(self, message: str, account: BankAccount | None = None, **fields: object) -> None:
        with self.assertRaises(ValidationError) as ctx:
            make_transaction(account or self.account, **fields)
        self.assertIn(message, ctx.exception.messages)


class TransactionPeriodTests(LedgerTestCase):
    def test_str(self) -> None:
        self.assertEqual(
            str(make_transaction(self.account)), "08/12/2026 - Courses fictives (-42.50 €)"
        )

    def test_period_derived_from_date(self) -> None:
        tx = make_transaction(self.account, date=date(2026, 12, 8))
        self.assertEqual(Transaction.objects.get(pk=tx.pk).period, "2026-12")

    def test_explicit_period_kept(self) -> None:
        tx = make_transaction(
            self.account,
            date=date(2026, 12, 30),
            period="2027-01",
            transaction_type=TransactionType.INCOME,
            amount=Decimal("1800.00"),
        )
        self.assertEqual(Transaction.objects.get(pk=tx.pk).period, "2027-01")

    def test_invalid_period_rejected(self) -> None:
        for period in ("2026-13", "2026-00", "2026-1", "12-2026", "2026/12"):
            with self.subTest(period=period):
                self.assertRejected(PERIOD_FORMAT_MESSAGE, period=period)
        self.assertFalse(Transaction.objects.exists())


class TransactionSignTests(LedgerTestCase):
    def test_accepted_signs(self) -> None:
        cases = [
            (TransactionType.OPENING_BALANCE, "-150.00"),
            (TransactionType.OPENING_BALANCE, "0.00"),
            (TransactionType.OPENING_BALANCE, "2500.00"),
            (TransactionType.INCOME, "1800.00"),
            (TransactionType.EXPENSE_FIXED, "-600.00"),
            (TransactionType.EXPENSE_VARIABLE, "-42.50"),
            (TransactionType.INTERNAL_TRANSFER, "-100.00"),
            (TransactionType.INTERNAL_TRANSFER, "100.00"),
        ]
        for transaction_type, amount in cases:
            with self.subTest(transaction_type=transaction_type, amount=amount):
                tx = make_transaction(
                    self.account, transaction_type=transaction_type, amount=Decimal(amount)
                )
                self.assertTrue(Transaction.objects.filter(pk=tx.pk).exists())

    def test_income_must_be_positive(self) -> None:
        for amount in ("0.00", "-10.00"):
            with self.subTest(amount=amount):
                self.assertRejected(
                    INCOME_NOT_POSITIVE_MESSAGE,
                    transaction_type=TransactionType.INCOME,
                    amount=Decimal(amount),
                )

    def test_expenses_must_be_negative(self) -> None:
        for transaction_type in (TransactionType.EXPENSE_FIXED, TransactionType.EXPENSE_VARIABLE):
            for amount in ("0.00", "10.00"):
                with self.subTest(transaction_type=transaction_type, amount=amount):
                    self.assertRejected(
                        EXPENSE_NOT_NEGATIVE_MESSAGE,
                        transaction_type=transaction_type,
                        amount=Decimal(amount),
                    )

    def test_transfer_cannot_be_zero(self) -> None:
        self.assertRejected(
            TRANSFER_ZERO_MESSAGE,
            transaction_type=TransactionType.INTERNAL_TRANSFER,
            amount=Decimal("0.00"),
        )

    def test_check_constraint_also_guards_the_database(self) -> None:
        """A plain QuerySet skips our guards and validation: the database still refuses."""
        invalid = Transaction(
            account=self.account,
            date=date(2026, 12, 8),
            period="2026-12",
            label="Revenu négatif",
            amount=Decimal("-10.00"),
            transaction_type=TransactionType.INCOME,
        )
        with self.assertRaises(IntegrityError), db_transaction.atomic():
            QuerySet(model=Transaction).bulk_create([invalid])


class TransactionReversalRulesTests(LedgerTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.original = make_transaction(self.account, amount=Decimal("-42.50"))

    def reversal_fields(self, **overrides: object) -> dict[str, object]:
        fields: dict[str, object] = {
            "transaction_type": TransactionType.REVERSAL,
            "reversed_transaction": self.original,
            "amount": Decimal("42.50"),
            "label": "Annulation fictive",
        }
        fields.update(overrides)
        return fields

    def test_exact_reversal_accepted(self) -> None:
        reversal = make_transaction(self.account, **self.reversal_fields())
        self.assertEqual(Transaction.objects.get(pk=self.original.pk).reversal, reversal)

    def test_reversal_requires_target(self) -> None:
        self.assertRejected(
            REVERSAL_TARGET_MISSING_MESSAGE,
            **self.reversal_fields(reversed_transaction=None),
        )

    def test_target_only_on_reversal(self) -> None:
        self.assertRejected(
            REVERSAL_TARGET_UNEXPECTED_MESSAGE,
            **self.reversal_fields(
                transaction_type=TransactionType.EXPENSE_VARIABLE, amount=Decimal("-42.50")
            ),
        )

    def test_amount_must_be_exact_opposite(self) -> None:
        for amount in ("-42.50", "40.00"):
            with self.subTest(amount=amount):
                self.assertRejected(
                    REVERSAL_AMOUNT_MESSAGE, **self.reversal_fields(amount=Decimal(amount))
                )

    def test_same_account_required(self) -> None:
        self.assertRejected(
            REVERSAL_ACCOUNT_MESSAGE,
            account=make_account(name="Autre compte"),
            **self.reversal_fields(),
        )

    def test_same_period_required(self) -> None:
        self.assertRejected(REVERSAL_PERIOD_MESSAGE, **self.reversal_fields(period="2027-01"))

    def test_transaction_reversed_only_once(self) -> None:
        make_transaction(self.account, **self.reversal_fields())
        with self.assertRaises(ValidationError):
            make_transaction(self.account, **self.reversal_fields())
