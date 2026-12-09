"""Admin of the budget reference data, through the test client (fictitious data only)."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from budget.forms import OPENING_BALANCE_DATE_REQUIRED_MESSAGE
from budget.models import (
    BankAccount,
    ExpenseCategory,
    HouseholdMember,
    IncomeType,
    Transaction,
    TransactionType,
)
from budget.forms import BankAccountForm
from budget.services.transactions import (
    OPENING_BALANCE_EXISTS_MESSAGE,
    create_opening_balance,
    reverse_transaction,
)
from budget.tests.factories import make_account, make_member, make_recurring_expense

User = get_user_model()

MEMBER_CHANGELIST_URL = reverse("admin:budget_householdmember_changelist")
MEMBER_ADD_URL = reverse("admin:budget_householdmember_add")


class ReferenceAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def test_pages_render(self) -> None:
        member = make_member("alice", first_name="Alice")
        category = ExpenseCategory.objects.create(name="Logement fictif")
        income_type = IncomeType.objects.create(name="Salaire fictif")
        urls = [
            MEMBER_CHANGELIST_URL,
            MEMBER_ADD_URL,
            reverse("admin:budget_householdmember_change", args=[member.pk]),
            reverse("admin:budget_expensecategory_changelist"),
            reverse("admin:budget_expensecategory_change", args=[category.pk]),
            reverse("admin:budget_incometype_changelist"),
            reverse("admin:budget_incometype_change", args=[income_type.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_add_member_sets_user(self) -> None:
        user = User.objects.create_user(username="carol")
        response = self.client.post(MEMBER_ADD_URL, {"user": user.pk, "is_active": "on"})
        self.assertRedirects(response, MEMBER_CHANGELIST_URL)
        self.assertEqual(HouseholdMember.objects.get().user, user)

    def test_member_user_is_locked_after_creation(self) -> None:
        member = make_member("alice")
        original_user = member.user
        other_user = User.objects.create_user(username="bob")
        response = self.client.post(
            reverse("admin:budget_householdmember_change", args=[member.pk]),
            {"user": other_user.pk},  # is_active left unchecked: deactivates
        )
        self.assertRedirects(response, MEMBER_CHANGELIST_URL)
        member.refresh_from_db()
        self.assertFalse(member.is_active)  # the form was saved...
        self.assertEqual(member.user, original_user)  # ...but the user was ignored

    def test_search_member_by_first_name(self) -> None:
        alice = make_member("alice", first_name="Alice")
        make_member("bob", first_name="Bob")
        response = self.client.get(MEMBER_CHANGELIST_URL, {"q": "ali"})
        self.assertQuerySetEqual(response.context["cl"].result_list, [alice])


ACCOUNT_CHANGELIST_URL = reverse("admin:budget_bankaccount_changelist")


class BankAccountAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def test_pages_render(self) -> None:
        account = make_account()
        for url in (
            ACCOUNT_CHANGELIST_URL,
            reverse("admin:budget_bankaccount_add"),
            reverse("admin:budget_bankaccount_change", args=[account.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_list_shows_balance_and_shortfall(self) -> None:
        account = make_account(name="Compte Joint")
        create_opening_balance(account=account, amount=Decimal("120.00"), date=date(2026, 1, 1))
        make_recurring_expense(account, amount=Decimal("784.81"))  # due every month, unpaid
        response = self.client.get(ACCOUNT_CHANGELIST_URL)
        self.assertContains(response, "120,00 €")
        self.assertContains(response, "À approvisionner : 664,81 €")

    def test_list_shows_ok_when_covered(self) -> None:
        account = make_account()
        create_opening_balance(account=account, amount=Decimal("600.00"), date=date(2026, 1, 1))
        make_recurring_expense(account)  # 600.00: equality is enough
        response = self.client.get(ACCOUNT_CHANGELIST_URL)
        self.assertContains(response, "600,00 €")
        self.assertNotContains(response, "À approvisionner")

    def _add_account(self, **extra: str) -> object:
        member = make_member("alice")
        data = {
            "bank_name": "Banque Fictive",
            "name": "Compte Test",
            "account_type": BankAccount.AccountType.CHECKING,
            "owners": [member.pk],
            "is_active": "on",
        }
        data.update(extra)
        return self.client.post(reverse("admin:budget_bankaccount_add"), data)

    def test_add_with_opening_balance(self) -> None:
        response = self._add_account(
            initial_balance="-35.50", initial_balance_date="2026-01-01"
        )
        self.assertRedirects(response, ACCOUNT_CHANGELIST_URL)
        opening = Transaction.objects.get()
        self.assertEqual(opening.account, BankAccount.objects.get())
        self.assertEqual(opening.transaction_type, TransactionType.OPENING_BALANCE)
        self.assertEqual(opening.amount, Decimal("-35.50"))  # stored as typed, negative
        self.assertEqual(opening.date, date(2026, 1, 1))
        self.assertEqual(opening.period, "2026-01")

    def test_add_with_zero_opening_balance(self) -> None:
        self._add_account(initial_balance="0", initial_balance_date="2026-01-01")
        self.assertEqual(Transaction.objects.get().amount, Decimal("0.00"))

    def test_add_without_opening_balance(self) -> None:
        response = self._add_account()
        self.assertRedirects(response, ACCOUNT_CHANGELIST_URL)
        self.assertTrue(BankAccount.objects.exists())
        self.assertFalse(Transaction.objects.exists())

    def test_add_refuses_balance_without_date(self) -> None:
        response = self._add_account(initial_balance="100.00")
        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        self.assertEqual(form.errors["initial_balance_date"], [OPENING_BALANCE_DATE_REQUIRED_MESSAGE])
        self.assertFalse(BankAccount.objects.exists())

    def _change_form_fields(self, account: BankAccount) -> dict[str, object]:
        response = self.client.get(reverse("admin:budget_bankaccount_change", args=[account.pk]))
        return response.context["adminform"].form.fields

    def _change_account(self, account: BankAccount, **extra: str) -> object:
        data = {
            "bank_name": account.bank_name,
            "name": account.name,
            "account_type": account.account_type,
            "owners": [make_member("bob").pk],
            "is_active": "on",
        }
        data.update(extra)
        return self.client.post(
            reverse("admin:budget_bankaccount_change", args=[account.pk]), data
        )

    def test_change_form_offers_opening_balance_while_missing(self) -> None:
        self.assertIn("initial_balance", self._change_form_fields(make_account()))

    def test_change_form_hides_opening_balance_once_recorded(self) -> None:
        account = make_account()
        create_opening_balance(account=account, amount=Decimal("10.00"), date=date(2026, 1, 1))
        self.assertNotIn("initial_balance", self._change_form_fields(account))

    def test_opening_balance_fields_return_after_reversal(self) -> None:
        account = make_account()
        opening = create_opening_balance(
            account=account, amount=Decimal("10.00"), date=date(2026, 1, 1)
        )
        reverse_transaction(opening)
        self.assertIn("initial_balance", self._change_form_fields(account))

    def test_change_records_missing_opening_balance(self) -> None:
        account = make_account()
        response = self._change_account(
            account, initial_balance="250.00", initial_balance_date="2026-01-01"
        )
        self.assertRedirects(response, ACCOUNT_CHANGELIST_URL)
        opening = Transaction.objects.get()
        self.assertEqual(opening.account, account)
        self.assertEqual(opening.transaction_type, TransactionType.OPENING_BALANCE)
        self.assertEqual(str(opening.amount), "250.00")

    def test_change_without_opening_balance_records_nothing(self) -> None:
        account = make_account()
        self.assertRedirects(self._change_account(account), ACCOUNT_CHANGELIST_URL)
        self.assertFalse(Transaction.objects.exists())

    def test_form_refuses_opening_balance_recorded_meanwhile(self) -> None:
        account = make_account()
        create_opening_balance(account=account, amount=Decimal("10.00"), date=date(2026, 1, 1))
        form = BankAccountForm(
            instance=account,
            data={
                "bank_name": account.bank_name,
                "name": account.name,
                "account_type": account.account_type,
                "owners": [make_member("bob").pk],
                "is_active": "on",
                "initial_balance": "20.00",
                "initial_balance_date": "2026-01-01",
            },
        )
        self.assertEqual(form.errors["initial_balance"], [OPENING_BALANCE_EXISTS_MESSAGE])
