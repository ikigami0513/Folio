"""Reference models: display names and validation rules (roadmap step 2).

Each rule of RecurringExpense is checked on both layers: ``full_clean()`` (what
the admin runs) and the database CHECK constraint (what guards ``objects.create()``).
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from budget.models import (
    BankAccount,
    ExpenseCategory,
    HouseholdMember,
    IncomeType,
    RecurringExpense,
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


class HouseholdMemberTests(TestCase):
    def test_str_uses_first_name(self) -> None:
        self.assertEqual(str(make_member("alice", first_name="Alice")), "Alice")

    def test_str_falls_back_to_username(self) -> None:
        self.assertEqual(str(make_member("bob")), "bob")

    def test_active_by_default(self) -> None:
        self.assertTrue(make_member("carol").is_active)

    def test_one_member_per_user(self) -> None:
        member = make_member("dave")
        with self.assertRaises(IntegrityError), transaction.atomic():
            HouseholdMember.objects.create(user=member.user)

    def test_user_with_member_cannot_be_deleted(self) -> None:
        member = make_member("erin")
        with self.assertRaises(ProtectedError), transaction.atomic():
            member.user.delete()
        self.assertTrue(HouseholdMember.objects.filter(pk=member.pk).exists())


class NamedReferenceTests(TestCase):
    """ExpenseCategory and IncomeType share the same shape and rules."""

    models = (ExpenseCategory, IncomeType)

    def test_str_is_name(self) -> None:
        for model in self.models:
            with self.subTest(model=model.__name__):
                self.assertEqual(str(model.objects.create(name="Loisirs")), "Loisirs")

    def test_active_by_default(self) -> None:
        for model in self.models:
            with self.subTest(model=model.__name__):
                self.assertTrue(model.objects.create(name="Divers").is_active)

    def test_duplicate_name_rejected_by_validation(self) -> None:
        for model in self.models:
            with self.subTest(model=model.__name__):
                model.objects.create(name="Logement")
                with self.assertRaises(ValidationError) as ctx:
                    model(name="Logement").full_clean()
                self.assertIn("name", ctx.exception.message_dict)

    def test_duplicate_name_rejected_by_database(self) -> None:
        for model in self.models:
            with self.subTest(model=model.__name__):
                model.objects.create(name="Santé")
                with self.assertRaises(IntegrityError), transaction.atomic():
                    model.objects.create(name="Santé")


class BankAccountTests(TestCase):
    def test_str_is_bank_and_name(self) -> None:
        self.assertEqual(str(make_account()), "Banque Fictive - Compte Test")

    def test_account_type_label_in_french(self) -> None:
        account = make_account(account_type=BankAccount.AccountType.JOINT)
        self.assertEqual(account.get_account_type_display(), "Compte joint")

    def test_unknown_account_type_rejected(self) -> None:
        account = BankAccount(bank_name="Banque Fictive", name="X", account_type="CRYPTO")
        with self.assertRaises(ValidationError) as ctx:
            account.full_clean()
        self.assertIn("account_type", ctx.exception.message_dict)

    def test_has_no_stored_balance(self) -> None:
        field_names = [field.name for field in BankAccount._meta.get_fields()]
        self.assertFalse([name for name in field_names if "balance" in name])

    def test_owners_and_reverse_relation(self) -> None:
        account = make_account(account_type=BankAccount.AccountType.JOINT)
        alice, bob = make_member("alice"), make_member("bob")
        account.owners.add(alice, bob)
        self.assertEqual(account.owners.count(), 2)
        self.assertEqual(list(alice.bank_accounts.all()), [account])


class RecurringExpenseTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.category = ExpenseCategory.objects.create(name="Logement")
        cls.account = make_account()

    def build(self, **overrides: object) -> RecurringExpense:
        """Return an unsaved, valid expense, with some fields overridden."""
        fields: dict[str, object] = {
            "label": "Loyer fictif",
            "amount": Decimal("600.00"),
            "category": self.category,
            "day_of_month": 5,
            "account": self.account,
        }
        fields.update(overrides)
        return RecurringExpense(**fields)

    def assert_rejected_by_database(self, **overrides: object) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.build(**overrides).save()

    def test_valid_expense_passes_validation(self) -> None:
        expense = self.build()
        expense.full_clean()
        self.assertEqual(str(expense), "Loyer fictif")
        self.assertTrue(expense.is_active)

    def test_members_can_be_shared(self) -> None:
        expense = self.build()
        expense.save()
        expense.members.add(make_member("alice"), make_member("bob"))
        self.assertEqual(expense.members.count(), 2)

    def test_amount_must_be_strictly_positive(self) -> None:
        for amount in (Decimal("0.00"), Decimal("-10.00")):
            with self.subTest(amount=amount):
                with self.assertRaises(ValidationError) as ctx:
                    self.build(amount=amount).full_clean()
                self.assertEqual(
                    ctx.exception.message_dict["amount"],
                    ["Le montant doit être strictement positif."],
                )

    def test_amount_enforced_by_database(self) -> None:
        self.assert_rejected_by_database(amount=Decimal("0.00"))

    def test_day_of_month_bounds_accepted(self) -> None:
        for day in (1, 31):
            with self.subTest(day=day):
                self.build(day_of_month=day).full_clean()

    def test_day_of_month_out_of_range_rejected(self) -> None:
        for day in (0, 32):
            with self.subTest(day=day):
                with self.assertRaises(ValidationError) as ctx:
                    self.build(day_of_month=day).full_clean()
                self.assertIn(
                    "Le jour de prélèvement doit être compris entre 1 et 31.",
                    ctx.exception.message_dict["day_of_month"],
                )

    def test_day_of_month_enforced_by_database(self) -> None:
        self.assert_rejected_by_database(day_of_month=32)

    def test_start_after_end_rejected(self) -> None:
        expense = self.build(start_date=date(2026, 6, 1), end_date=date(2026, 5, 31))
        with self.assertRaises(ValidationError) as ctx:
            expense.full_clean()
        self.assertEqual(
            ctx.exception.message_dict[NON_FIELD_ERRORS],
            ["La date de début doit être antérieure ou égale à la date de fin."],
        )

    def test_same_or_open_dates_accepted(self) -> None:
        day = date(2026, 6, 1)
        for start, end in ((day, day), (day, None), (None, day), (None, None)):
            with self.subTest(start=start, end=end):
                self.build(start_date=start, end_date=end).full_clean()

    def test_date_order_enforced_by_database(self) -> None:
        self.assert_rejected_by_database(
            start_date=date(2026, 6, 1), end_date=date(2026, 5, 31)
        )
