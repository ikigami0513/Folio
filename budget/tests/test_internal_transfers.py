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
from budget.services.analytics import household_breakdown
from budget.services.balances import current_balance
from budget.services.transactions import (
    TRANSFER_SAME_ACCOUNT_MESSAGE,
    create_internal_transfer,
    create_opening_balance,
    create_transaction,
    reverse_transaction,
)
from budget.tests.factories import make_account, make_member, make_recurring_expense

DAY = date(2026, 12, 8)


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
        self.assertEqual(current_balance(self.checking), Decimal("700.00"))
        self.assertEqual(current_balance(self.savings), Decimal("350.00"))

    def test_no_impact_on_incomes_expenses_prorata_and_breakdown(self) -> None:
        alice = make_member("alice", "Alice")
        bob = make_member("bob", "Bob")
        for amount, member in (("2000.00", alice), ("1000.00", bob)):
            create_transaction(
                account=self.checking,
                transaction_type=TransactionType.INCOME,
                amount=Decimal(amount),
                date=DAY,
                label="Salaire fictif",
                members=[member],
            )
        create_transaction(
            account=self.checking,
            transaction_type=TransactionType.EXPENSE_VARIABLE,
            amount=Decimal("80.00"),
            date=DAY,
            label="Courses fictives",
        )
        make_recurring_expense(self.checking, [alice, bob])
        before = household_breakdown("2026-12")
        self.transfer()
        reverse_transaction(self.transfer(amount=Decimal("45.00"))[0])
        after = household_breakdown("2026-12")
        self.assertEqual(after, before)
        self.assertEqual(
            (after.income_total, after.fixed_total, after.variable_total),
            (Decimal("3000.00"), Decimal("600.00"), Decimal("80.00")),
        )
        self.assertEqual(
            {line.member: line.prorata for line in after.members},
            {alice: Decimal("66.67"), bob: Decimal("33.33")},
        )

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
        self.assertEqual(current_balance(self.checking), Decimal("1000.00"))
        self.assertEqual(current_balance(self.savings), Decimal("50.00"))
        for leg in (debit, credit):
            self.assertTrue(Transaction.objects.filter(reversed_transaction=leg).exists())
