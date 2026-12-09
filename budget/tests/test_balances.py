"""Axis 2 of docs/SPEC.md section 6: balances and opening balances.

The balance of an account is the sum of all its ledger rows
(``current_balance``); the running balance of a row is its account's balance
right after it, rows ordered by date then id, whatever filter the list carries
(``with_running_balance``). Figures are compared as text too: on SQLite a sum
that is not rounded to the cent is equal in value (``Decimal("-0.300000000000000")
== Decimal("-0.30")``) but wrong on screen.
"""
from datetime import date
from decimal import Decimal

from django.db.models import QuerySet
from django.test import TestCase

from budget.models import BankAccount, Transaction, TransactionType
from budget.services.balances import current_balance, with_running_balance
from budget.services.transactions import (
    create_internal_transfer,
    create_opening_balance,
    create_transaction,
    reverse_transaction,
)
from budget.tests.factories import make_account


def add_entry(
    account: BankAccount, transaction_type: str, amount: str, day: date, label: str
) -> Transaction:
    """Record a fictitious income or expense through the service (amount entered positive)."""
    return create_transaction(
        account=account,
        transaction_type=transaction_type,
        amount=Decimal(amount),
        date=day,
        label=label,
    )


class BalanceAssertions(TestCase):
    def assertCents(self, value: object, expected: str) -> None:
        """The value is a Decimal rounded to the cent, equal to ``expected``."""
        self.assertIsInstance(value, Decimal)
        self.assertEqual(str(value), expected)


class CurrentBalanceTests(BalanceAssertions):
    def test_account_without_transaction_is_zero(self) -> None:
        self.assertCents(current_balance(make_account()), "0.00")

    def test_opening_balance_zero_positive_or_negative(self) -> None:
        for amount in ("0.00", "1500.00", "-250.75"):
            with self.subTest(amount=amount):
                account = make_account(name=f"Compte {amount}")
                create_opening_balance(
                    account=account, amount=Decimal(amount), date=date(2026, 12, 1)
                )
                self.assertCents(current_balance(account), amount)

    def test_sum_of_every_type(self) -> None:
        checking = make_account(name="Courant fictif")
        savings = make_account(
            name="Épargne fictive", account_type=BankAccount.AccountType.SAVINGS
        )
        day = date(2026, 12, 8)
        create_opening_balance(account=checking, amount=Decimal("1000.00"), date=day)
        add_entry(checking, TransactionType.INCOME, "2000.00", day, "Salaire fictif")
        groceries = add_entry(
            checking, TransactionType.EXPENSE_VARIABLE, "80.00", day, "Courses fictives"
        )
        create_internal_transfer(
            source_account=checking,
            destination_account=savings,
            amount=Decimal("300.00"),
            date=day,
            label="Virement fictif",
        )
        reverse_transaction(groceries)
        # 1000 + 2000 - 80 - 300 + 80 (reversal): the cancelled expense no longer counts.
        self.assertCents(current_balance(checking), "2700.00")
        self.assertCents(current_balance(savings), "300.00")

    def test_rounded_to_the_cent(self) -> None:
        account = make_account()
        create_opening_balance(account=account, amount=Decimal("0.00"), date=date(2026, 12, 1))
        for amount in ("0.10", "0.20"):
            add_entry(
                account, TransactionType.EXPENSE_VARIABLE, amount, date(2026, 12, 2), "Café fictif"
            )
        self.assertCents(current_balance(account), "-0.30")


class RunningBalanceTests(BalanceAssertions):
    def setUp(self) -> None:
        self.account = make_account(name="Courant fictif")
        create_opening_balance(
            account=self.account, amount=Decimal("100.00"), date=date(2026, 11, 30)
        )
        self.groceries = add_entry(
            self.account,
            TransactionType.EXPENSE_VARIABLE,
            "30.00",
            date(2026, 12, 5),
            "Courses fictives",
        )
        add_entry(
            self.account, TransactionType.INCOME, "50.00", date(2026, 12, 10), "Salaire fictif"
        )

    def running(
        self, queryset: QuerySet[Transaction] | None = None, **filters: object
    ) -> list[tuple[str, str]]:
        """(label, running balance as text) of the account's rows, in list order."""
        rows = with_running_balance(queryset).filter(account=self.account, **filters)
        for row in rows:
            self.assertIsInstance(row.running_balance, Decimal)
        return [(row.label, str(row.running_balance)) for row in rows]

    def test_ordered_by_date(self) -> None:
        self.assertEqual(
            self.running(),
            [
                ("Solde initial", "100.00"),
                ("Courses fictives", "70.00"),
                ("Salaire fictif", "120.00"),
            ],
        )

    def test_same_date_ordered_by_id(self) -> None:
        add_entry(
            self.account,
            TransactionType.EXPENSE_VARIABLE,
            "10.00",
            date(2026, 12, 5),
            "Pharmacie fictive",
        )
        self.assertEqual(
            self.running(),
            [
                ("Solde initial", "100.00"),
                ("Courses fictives", "70.00"),
                ("Pharmacie fictive", "60.00"),
                ("Salaire fictif", "110.00"),
            ],
        )

    def test_backdated_entry_recorded_later(self) -> None:
        add_entry(
            self.account,
            TransactionType.EXPENSE_VARIABLE,
            "20.00",
            date(2026, 12, 1),
            "Oubli antidaté",
        )
        self.assertEqual(
            self.running(),
            [
                ("Solde initial", "100.00"),
                ("Oubli antidaté", "80.00"),
                ("Courses fictives", "50.00"),
                ("Salaire fictif", "100.00"),
            ],
        )
        self.assertCents(current_balance(self.account), "100.00")

    def test_filtered_list_keeps_earlier_rows_in_the_sum(self) -> None:
        expected = [("Courses fictives", "70.00"), ("Salaire fictif", "120.00")]
        # Filter added after the annotation, as the admin changelist does.
        self.assertEqual(self.running(period="2026-12"), expected)
        # Filter applied before: the subquery still reads the whole account.
        self.assertEqual(self.running(Transaction.objects.filter(period="2026-12")), expected)
        self.assertEqual(
            self.running(transaction_type=TransactionType.INCOME),
            [("Salaire fictif", "120.00")],
        )

    def test_accounts_are_independent(self) -> None:
        other = make_account(name="Joint fictif", account_type=BankAccount.AccountType.JOINT)
        create_opening_balance(account=other, amount=Decimal("500.00"), date=date(2026, 12, 1))
        add_entry(
            other, TransactionType.EXPENSE_VARIABLE, "45.00", date(2026, 12, 6), "Restaurant fictif"
        )
        self.assertEqual(
            self.running(),
            [
                ("Solde initial", "100.00"),
                ("Courses fictives", "70.00"),
                ("Salaire fictif", "120.00"),
            ],
        )
        other_rows = with_running_balance().filter(account=other)
        self.assertEqual(
            [str(row.running_balance) for row in other_rows], ["500.00", "455.00"]
        )

    def test_reversal_counts_at_its_date_and_keeps_history(self) -> None:
        reverse_transaction(self.groceries, date=date(2026, 12, 20))
        self.assertEqual(
            self.running(),
            [
                ("Solde initial", "100.00"),
                ("Courses fictives", "70.00"),
                ("Salaire fictif", "120.00"),
                ("Annulation : Courses fictives", "150.00"),
            ],
        )
