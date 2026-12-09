"""Axis 3 of docs/SPEC.md section 6: internal transfers.

A transfer moves money between two household accounts: both legs or none,
an exact effect on both balances, no effect on the incomes and expenses of the
period, and a reversal that cancels both legs at once.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from budget.models import (
    AMOUNT_NOT_POSITIVE_MESSAGE,
    BankAccount,
    Transaction,
    TransactionType,
)
from budget.services.transactions import (
    TRANSFER_SAME_ACCOUNT_MESSAGE,
    create_internal_transfer,
    create_opening_balance,
    create_transaction,
    reverse_transaction,
)
from budget.tests.factories import make_account

DAY = date(2026, 12, 8)


def balance(account: BankAccount) -> Decimal:
    """Sum of the account's ledger rows (balances.py does not exist yet)."""
    return sum(
        (t.amount for t in Transaction.objects.filter(account=account)), Decimal("0.00")
    )


def income_and_expense_totals(period: str) -> tuple[Decimal, Decimal]:
    """Totals of incomes and of expenses of a period, transfers excluded by type."""
    rows = Transaction.objects.filter(period=period)
    incomes = sum(
        (t.amount for t in rows if t.transaction_type == TransactionType.INCOME),
        Decimal("0.00"),
    )
    expenses = sum(
        (
            t.amount
            for t in rows
            if t.transaction_type
            in (TransactionType.EXPENSE_FIXED, TransactionType.EXPENSE_VARIABLE)
        ),
        Decimal("0.00"),
    )
    return incomes, expenses


class InternalTransferTests(TestCase):
    def setUp(self) -> None:
        self.checking = make_account(name="Courant fictif")
        self.savings = make_account(
            name="Épargne fictive", account_type=BankAccount.AccountType.SAVINGS
        )
        create_opening_balance(account=self.checking, amount=Decimal("1000.00"), date=DAY)
        create_opening_balance(account=self.savings, amount=Decimal("50.00"), date=DAY)

    def transfer(self, **overrides: object) -> tuple[Transaction, Transaction]:
        fields: dict[str, object] = {
            "source_account": self.checking,
            "destination_account": self.savings,
            "amount": Decimal("300.00"),
            "date": DAY,
            "label": "Virement fictif",
        }
        fields.update(overrides)
        return create_internal_transfer(**fields)

    def assertRejected(self, message: str, **overrides: object) -> None:
        count = Transaction.objects.count()
        with self.assertRaises(ValidationError) as ctx:
            self.transfer(**overrides)
        self.assertIn(message, ctx.exception.messages)
        self.assertEqual(Transaction.objects.count(), count)

    def test_two_legs_created(self) -> None:
        debit, credit = self.transfer()
        legs = Transaction.objects.filter(transaction_type=TransactionType.INTERNAL_TRANSFER)
        self.assertEqual(legs.count(), 2)
        self.assertEqual((debit.account, debit.amount), (self.checking, Decimal("-300.00")))
        self.assertEqual((credit.account, credit.amount), (self.savings, Decimal("300.00")))
        self.assertIsNotNone(debit.transfer_group_id)
        self.assertEqual(debit.transfer_group_id, credit.transfer_group_id)
        self.assertEqual((debit.period, credit.period), ("2026-12", "2026-12"))

    def test_exact_impact_on_both_balances(self) -> None:
        self.transfer()
        self.assertEqual(balance(self.checking), Decimal("700.00"))
        self.assertEqual(balance(self.savings), Decimal("350.00"))

    def test_no_impact_on_incomes_and_expenses(self) -> None:
        create_transaction(
            account=self.checking,
            transaction_type=TransactionType.INCOME,
            amount=Decimal("2000.00"),
            date=DAY,
            label="Salaire fictif",
        )
        create_transaction(
            account=self.checking,
            transaction_type=TransactionType.EXPENSE_VARIABLE,
            amount=Decimal("80.00"),
            date=DAY,
            label="Courses fictives",
        )
        before = income_and_expense_totals("2026-12")
        self.transfer()
        self.assertEqual(income_and_expense_totals("2026-12"), before)
        self.assertEqual(before, (Decimal("2000.00"), Decimal("-80.00")))

    def test_no_leg_when_second_leg_fails(self) -> None:
        unsaved = BankAccount(
            bank_name="Banque Fictive", name="Fantôme", account_type=BankAccount.AccountType.CHECKING
        )
        count = Transaction.objects.count()
        with self.assertRaises(ValidationError):
            self.transfer(destination_account=unsaved)
        self.assertEqual(Transaction.objects.count(), count)

    def test_same_account_rejected(self) -> None:
        same = BankAccount.objects.get(pk=self.checking.pk)
        self.assertRejected(TRANSFER_SAME_ACCOUNT_MESSAGE, destination_account=same)

    def test_non_positive_amount_rejected(self) -> None:
        for amount in ("0.00", "-300.00"):
            with self.subTest(amount=amount):
                self.assertRejected(AMOUNT_NOT_POSITIVE_MESSAGE, amount=Decimal(amount))

    def test_reversal_cancels_both_legs(self) -> None:
        debit, credit = self.transfer()
        reversals = reverse_transaction(debit)
        self.assertEqual(len(reversals), 2)
        self.assertEqual(balance(self.checking), Decimal("1000.00"))
        self.assertEqual(balance(self.savings), Decimal("50.00"))
        for leg in (debit, credit):
            self.assertTrue(Transaction.objects.filter(reversed_transaction=leg).exists())
