"""Internal transfer page of TransactionAdmin, through the test client (fictitious data only)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from budget.models import AMOUNT_NOT_POSITIVE_MESSAGE, Transaction, TransactionType
from budget.services.transactions import TRANSFER_SAME_ACCOUNT_MESSAGE
from budget.tests.factories import make_account

User = get_user_model()

TRANSFER_URL = reverse("admin:budget_transaction_internal_transfer")
CHANGELIST_URL = reverse("admin:budget_transaction_changelist")


class InternalTransferPageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.checking = make_account(name="Compte courant fictif")
        cls.savings = make_account(name="Livret fictif")
        cls.closed = make_account(name="Compte clos fictif", is_active=False)

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def post(self, **overrides: str):
        """POST a valid transfer of 120.00 from checking to savings; overrides change any field."""
        data = {
            "source_account": str(self.checking.pk),
            "destination_account": str(self.savings.pk),
            "amount": "120.00",
            "date": "2026-12-08",
            "label": "Épargne fictive",
            "notes": "Note fictive",
        }
        data.update(overrides)
        return self.client.post(TRANSFER_URL, data)

    def test_page_renders_with_active_accounts_only(self) -> None:
        response = self.client.get(TRANSFER_URL)
        self.assertEqual(response.status_code, 200)
        offered = list(response.context["form"].fields["source_account"].queryset)
        self.assertEqual(set(offered), {self.checking, self.savings})

    def test_valid_post_creates_both_legs(self) -> None:
        response = self.post()
        self.assertRedirects(response, CHANGELIST_URL)
        debit, credit = Transaction.objects.order_by("id")
        self.assertEqual(Transaction.objects.count(), 2)
        for leg in (debit, credit):
            with self.subTest(leg=leg.pk):
                self.assertEqual(leg.transaction_type, TransactionType.INTERNAL_TRANSFER)
                self.assertEqual(leg.period, "2026-12")
                self.assertEqual(leg.label, "Épargne fictive")
                self.assertEqual(leg.notes, "Note fictive")
        self.assertEqual(debit.account, self.checking)
        self.assertEqual(str(debit.amount), "-120.00")
        self.assertEqual(credit.account, self.savings)
        self.assertEqual(str(credit.amount), "120.00")
        self.assertIsNotNone(debit.transfer_group_id)
        self.assertEqual(debit.transfer_group_id, credit.transfer_group_id)
        texts = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any("Virement de 120,00" in text for text in texts))

    def test_same_account_is_refused_next_to_the_field(self) -> None:
        response = self.post(destination_account=str(self.checking.pk))
        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"], "destination_account", TRANSFER_SAME_ACCOUNT_MESSAGE
        )
        self.assertFalse(Transaction.objects.exists())

    def test_zero_or_negative_amount_is_refused(self) -> None:
        for amount in ("0", "0.00", "-5.00"):
            with self.subTest(amount=amount):
                response = self.post(amount=amount)
                self.assertEqual(response.status_code, 200)
                self.assertFormError(
                    response.context["form"], "amount", AMOUNT_NOT_POSITIVE_MESSAGE
                )
        self.assertFalse(Transaction.objects.exists())

    def test_inactive_account_is_refused(self) -> None:
        response = self.post(source_account=str(self.closed.pk))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("source_account"))
        self.assertFalse(Transaction.objects.exists())

    def test_refused_without_add_permission(self) -> None:
        viewer = User.objects.create_user(username="lecteur", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_transaction"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(TRANSFER_URL).status_code, 403)
        self.assertEqual(self.post().status_code, 403)
        self.assertFalse(Transaction.objects.exists())


class SidebarTransferEntryTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )

    @staticmethod
    def entries(response) -> dict[str, dict]:
        """Sidebar entries of the page, by title."""
        return {
            item["title"]: item
            for group in response.context["sidebar_navigation"]
            for item in group["items"]
        }

    def test_groups_follow_the_architecture_document(self) -> None:
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("admin:index"))
        titles = [group["title"] for group in response.context["sidebar_navigation"]]
        self.assertEqual(
            titles,
            [
                "Vue d'ensemble",
                "Finances",
                "Coffre documentaire",
                "Inventaire & Stock",
                "Projets & Chantiers",
                "Administration",
            ],
        )

    def test_entry_links_to_the_transfer_page_and_is_the_only_one_active(self) -> None:
        self.client.force_login(self.admin_user)
        entries = self.entries(self.client.get(TRANSFER_URL))
        transfer = entries["Nouveau virement interne"]
        self.assertEqual(transfer["link"], TRANSFER_URL)
        self.assertTrue(transfer["has_permission"])
        self.assertTrue(transfer["active"])
        self.assertFalse(entries["Transactions"]["active"])

    def test_entry_hidden_without_add_permission(self) -> None:
        viewer = User.objects.create_user(username="lecteur", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_transaction"))
        self.client.force_login(viewer)
        entries = self.entries(self.client.get(CHANGELIST_URL))
        self.assertFalse(entries["Nouveau virement interne"]["has_permission"])
        self.assertTrue(entries["Transactions"]["has_permission"])
        self.assertTrue(entries["Transactions"]["active"])
        self.assertFalse(entries["Documents"]["has_permission"])
