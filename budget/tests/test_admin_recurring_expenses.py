"""Admin of fixed charges, through the test client: pages, status column, pay action."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from budget.services.recurring import (
    RECURRING_ALREADY_PAID_MESSAGE,
    RECURRING_NOT_DUE_MESSAGE,
    current_period,
    fixed_payments,
    pay_recurring_expense,
)
from budget.tests.factories import make_account, make_member, make_recurring_expense

CHANGELIST_URL = reverse("admin:budget_recurringexpense_changelist")


class RecurringExpenseAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = get_user_model().objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.account = make_account()
        cls.member = make_member("alice")

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def _pay(self, *charges: object) -> list[str]:
        """Run the pay action on the charges; return the messages shown to the user."""
        response = self.client.post(
            CHANGELIST_URL,
            {"action": "pay_for_current_month", "_selected_action": [c.pk for c in charges]},
        )
        self.assertRedirects(response, CHANGELIST_URL)
        return [str(message) for message in get_messages(response.wsgi_request)]

    def test_pages_render(self) -> None:
        charge = make_recurring_expense(self.account, [self.member])
        for url in (
            CHANGELIST_URL,
            reverse("admin:budget_recurringexpense_add"),
            reverse("admin:budget_recurringexpense_change", args=[charge.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_pay_action_records_payment(self) -> None:
        charge = make_recurring_expense(self.account, [self.member])
        shown = self._pay(charge)
        payment = fixed_payments(current_period()).get()
        self.assertEqual(payment.recurring_expense, charge)
        self.assertEqual(payment.amount, Decimal("-600.00"))
        self.assertQuerySetEqual(payment.members.all(), [self.member])
        self.assertEqual(shown, [f"1 charge(s) pointée(s) pour {current_period()}."])

    def test_pay_action_skips_already_paid_charge(self) -> None:
        rent = make_recurring_expense(self.account, label="Loyer fictif")
        internet = make_recurring_expense(self.account, label="Box fictive", amount=Decimal("30.00"))
        pay_recurring_expense(rent, period=current_period())
        shown = self._pay(rent, internet)
        self.assertEqual(fixed_payments(current_period()).filter(recurring_expense=rent).count(), 1)
        self.assertTrue(fixed_payments(current_period()).filter(recurring_expense=internet).exists())
        self.assertIn(f"Loyer fictif : {RECURRING_ALREADY_PAID_MESSAGE}", shown)
        self.assertIn(f"1 charge(s) pointée(s) pour {current_period()}.", shown)

    def test_pay_action_reports_charge_not_due(self) -> None:
        charge = make_recurring_expense(self.account, is_active=False)
        shown = self._pay(charge)
        self.assertFalse(fixed_payments(current_period()).exists())
        self.assertEqual(shown, [f"Loyer fictif : {RECURRING_NOT_DUE_MESSAGE}"])

    def test_status_column(self) -> None:
        paid = make_recurring_expense(self.account, label="Loyer fictif")
        make_recurring_expense(self.account, label="Box fictive")
        pay_recurring_expense(paid, period=current_period())
        response = self.client.get(CHANGELIST_URL)
        self.assertContains(response, "Payée")
        self.assertContains(response, "À payer")

    def test_pay_action_hidden_without_add_transaction_permission(self) -> None:
        staff = get_user_model().objects.create_user(username="gestionnaire", is_staff=True)
        # The delete permission keeps Django's own bulk delete action, so the
        # action menu exists and we can check the pay action is not in it.
        staff.user_permissions.add(
            *Permission.objects.filter(
                codename__in=[
                    "view_recurringexpense",
                    "change_recurringexpense",
                    "delete_recurringexpense",
                ]
            )
        )
        self.client.force_login(staff)
        response = self.client.get(CHANGELIST_URL)
        choices = dict(response.context["action_form"].fields["action"].choices)
        self.assertIn("delete_selected", choices)
        self.assertNotIn("pay_for_current_month", choices)
