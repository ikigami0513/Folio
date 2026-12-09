"""Dashboard page through the test client (docs/SPEC.md section 5.1): blocks and figures."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from budget.formatting import euros
from budget.models import BankAccount, RecurringExpense, TransactionType
from budget.services.recurring import (
    RECURRING_ALREADY_PAID_MESSAGE,
    RECURRING_NOT_DUE_MESSAGE,
    fixed_payments,
)
from budget.services.transactions import create_opening_balance, create_transaction
from budget.tests.factories import make_account, make_member, make_recurring_expense

INDEX_URL = reverse("admin:index")
DASHBOARD_TEMPLATE = "budget/dashboard.html"
DAY = date(2026, 12, 1)
User = get_user_model()


class EurosFormatTests(SimpleTestCase):
    def test_french_format_with_non_breaking_space(self) -> None:
        self.assertEqual(euros(Decimal("664.81")), "664,81 €")
        self.assertEqual(euros(Decimal("-1234.5")), "-1234,50 €")
        self.assertEqual(euros(Decimal("0")), "0,00 €")


class DashboardPageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def _income(self, account: BankAccount, member: object, amount: str, day: date = DAY) -> None:
        create_transaction(
            account=account,
            transaction_type=TransactionType.INCOME,
            amount=Decimal(amount),
            date=day,
            label="Salaire fictif",
            members=[member],
        )

    def test_empty_database(self) -> None:
        response = self.client.get(INDEX_URL)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, DASHBOARD_TEMPLATE)
        self.assertContains(response, "Aucun compte actif.")
        self.assertContains(response, "Aucune charge fixe due sur cette période.")
        self.assertContains(response, "Aucun membre actif.")
        self.assertNotContains(response, "Comptes à approvisionner")

    def test_figures_of_the_period(self) -> None:
        alice, bob = make_member("alice", "Alice"), make_member("bob", "Bob")
        joint = make_account(name="Joint", account_type=BankAccount.AccountType.JOINT)
        salary = make_account(name="Courant")
        create_opening_balance(account=joint, amount=Decimal("100.00"), date=DAY)
        self._income(salary, alice, "3000.00")
        self._income(salary, bob, "1000.00")
        create_transaction(
            account=salary,
            transaction_type=TransactionType.EXPENSE_VARIABLE,
            amount=Decimal("50.00"),
            date=DAY,
            label="Courses fictives",
        )
        make_recurring_expense(joint, [alice, bob])

        response = self.client.get(INDEX_URL, {"period": "2026-12"})

        self.assertEqual(response.status_code, 200)
        for text in (
            "Finances : 2026-12",
            "Comptes à approvisionner",
            "500,00 € à approvisionner",
            "4000,00 €",  # incomes
            "600,00 €",  # fixed charges, still to pay
            "50,00 €",  # variable expenses
            "4050,00 €",  # current accounts: 100 + 4000 - 50
            "75,00 %",
            "450,00 €",  # Alice's fixed share
            "À payer",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)

    def test_prorata_fallback_is_shown(self) -> None:
        alice = make_member("alice", "Alice")
        self._income(make_account(), alice, "2000.00", day=date(2026, 11, 15))
        response = self.client.get(INDEX_URL, {"period": "2026-12"})
        self.assertContains(response, "Prorata basé sur 2026-11")

    def test_malformed_period(self) -> None:
        response = self.client.get(INDEX_URL, {"period": "2026-13"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Période invalide")

    def test_default_dashboard_without_ledger_permission(self) -> None:
        self.client.force_login(User.objects.create_user(username="invite", is_staff=True))
        response = self.client.get(INDEX_URL)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateNotUsed(response, DASHBOARD_TEMPLATE)


class DashboardPayButtonTests(TestCase):
    """The "Marquer comme payé" button: a CSRF-protected POST, back on the same period."""

    PERIOD = "2026-12"

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.charge = make_recurring_expense(make_account(), [make_member("alice", "Alice")])

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def _pay_url(self, charge: RecurringExpense) -> str:
        return reverse("admin:budget_recurringexpense_pay", args=[charge.pk])

    def _pay(self, charge: RecurringExpense, client: Client | None = None) -> list[str]:
        """Post the button of a charge; check the redirect; return the messages shown."""
        response = (client or self.client).post(self._pay_url(charge), {"period": self.PERIOD})
        self.assertRedirects(response, f"{INDEX_URL}?period={self.PERIOD}")
        return [str(message) for message in get_messages(response.wsgi_request)]

    def _viewer(self) -> object:
        """Staff user who may see the dashboard but not add a transaction."""
        user = User.objects.create_user(username="lecteur", is_staff=True)
        user.user_permissions.add(Permission.objects.get(codename="view_transaction"))
        return user

    def test_button_shown_for_unpaid_charge_only(self) -> None:
        other = make_recurring_expense(self.charge.account, label="Assurance fictive")
        self._pay(other)
        response = self.client.get(INDEX_URL, {"period": self.PERIOD})
        self.assertContains(response, self._pay_url(self.charge))
        self.assertNotContains(response, self._pay_url(other))

    def test_post_records_payment_on_the_period(self) -> None:
        shown = self._pay(self.charge)
        payment = fixed_payments(self.PERIOD).get()
        self.assertEqual(payment.recurring_expense, self.charge)
        self.assertEqual(payment.amount, Decimal("-600.00"))
        self.assertEqual(shown, [f"{self.charge} pointée pour 2026-12 (600,00\u00a0€)."])
        response = self.client.get(INDEX_URL, {"period": self.PERIOD})
        self.assertContains(response, "Payée")

    def test_second_payment_refused(self) -> None:
        self._pay(self.charge)
        shown = self._pay(self.charge)
        self.assertEqual(fixed_payments(self.PERIOD).count(), 1)
        self.assertEqual(shown, [f"{self.charge} : {RECURRING_ALREADY_PAID_MESSAGE}"])

    def test_charge_not_due_refused(self) -> None:
        inactive = make_recurring_expense(self.charge.account, label="Ancienne", is_active=False)
        shown = self._pay(inactive)
        self.assertFalse(fixed_payments(self.PERIOD).exists())
        self.assertEqual(shown, [f"{inactive} : {RECURRING_NOT_DUE_MESSAGE}"])

    def test_get_refused(self) -> None:
        response = self.client.get(self._pay_url(self.charge), {"period": self.PERIOD})
        self.assertEqual(response.status_code, 405)
        self.assertFalse(fixed_payments(self.PERIOD).exists())

    def test_refused_without_add_transaction(self) -> None:
        self.client.force_login(self._viewer())
        response = self.client.post(self._pay_url(self.charge), {"period": self.PERIOD})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(fixed_payments(self.PERIOD).exists())
        response = self.client.get(INDEX_URL, {"period": self.PERIOD})
        self.assertTemplateUsed(response, DASHBOARD_TEMPLATE)
        self.assertNotContains(response, "Marquer comme payé")

    def test_csrf_token_required(self) -> None:
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin_user)
        response = client.post(self._pay_url(self.charge), {"period": self.PERIOD})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(fixed_payments(self.PERIOD).exists())
