"""Factories of fictitious data shared by the test modules (never real data)."""
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from budget.models import (
    BankAccount,
    ExpenseCategory,
    HouseholdMember,
    RecurringExpense,
    Transaction,
    TransactionType,
)

User = get_user_model()


def make_member(username: str, first_name: str = "") -> HouseholdMember:
    """Create a fictitious user and its household profile."""
    user = User.objects.create_user(username=username, first_name=first_name)
    return HouseholdMember.objects.create(user=user)


def make_account(**overrides: object) -> BankAccount:
    """Create a fictitious bank account."""
    fields: dict[str, object] = {
        "bank_name": "Banque Fictive",
        "name": "Compte Test",
        "account_type": BankAccount.AccountType.CHECKING,
    }
    fields.update(overrides)
    return BankAccount.objects.create(**fields)


def make_transaction(account: BankAccount, **overrides: object) -> Transaction:
    """Insert a valid fictitious variable expense; overrides change any field."""
    fields: dict[str, object] = {
        "date": date(2026, 12, 8),
        "label": "Courses fictives",
        "amount": Decimal("-42.50"),
        "transaction_type": TransactionType.EXPENSE_VARIABLE,
    }
    fields.update(overrides)
    return Transaction.objects.create(account=account, **fields)


def make_recurring_expense(
    account: BankAccount,
    members: Iterable[HouseholdMember] = (),
    **overrides: object,
) -> RecurringExpense:
    """Create a fictitious monthly charge of 600.00 on the account; overrides change any field."""
    category, _ = ExpenseCategory.objects.get_or_create(name="Logement fictif")
    fields: dict[str, object] = {
        "label": "Loyer fictif",
        "amount": Decimal("600.00"),
        "category": category,
        "day_of_month": 5,
        "account": account,
    }
    fields.update(overrides)
    expense = RecurringExpense.objects.create(**fields)
    expense.members.set(members)
    return expense
