"""Admin of the ledger (TransactionAdmin), through the test client (fictitious data only)."""
from datetime import date
from decimal import Decimal

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from budget.models import AMOUNT_NOT_POSITIVE_MESSAGE, Transaction, TransactionType
from budget.services.transactions import (
    ALREADY_REVERSED_MESSAGE,
    REVERSAL_OF_REVERSAL_MESSAGE,
    attach_documents,
    create_internal_transfer,
    reverse_transaction,
)
from budget.tests.factories import make_account, make_member, make_transaction
from documents.tests.base import TemporaryMediaTestCase
from documents.models import Document
from documents.tests.factories import make_document, upload

User = get_user_model()

CHANGELIST_URL = reverse("admin:budget_transaction_changelist")
ADD_URL = reverse("admin:budget_transaction_add")


class ChangelistMixin:
    """Reads the rows of the transaction changelist (no test method: safe to share)."""

    def listed(self, **params: str) -> list[Transaction]:
        """Rows shown by the changelist for the given query parameters."""
        response = self.client.get(CHANGELIST_URL, params)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)


class TransactionAdminTests(ChangelistMixin, TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.account = make_account()
        cls.income = make_transaction(
            cls.account,
            date=date(2026, 11, 28),
            label="Salaire fictif",
            amount=Decimal("500.00"),
            transaction_type=TransactionType.INCOME,
        )
        cls.expense = make_transaction(cls.account)  # 2026-12-08, -42.50

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def test_pages_render(self) -> None:
        urls = [
            CHANGELIST_URL,
            reverse("admin:budget_transaction_change", args=[self.expense.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_detail_page_is_read_only(self) -> None:
        url = reverse("admin:budget_transaction_change", args=[self.expense.pk])
        response = self.client.get(url)
        self.assertFalse(response.context["has_change_permission"])
        self.assertFalse(response.context["has_delete_permission"])

    def test_change_is_refused(self) -> None:
        url = reverse("admin:budget_transaction_change", args=[self.expense.pk])
        response = self.client.post(url, {"label": "Libellé modifié", "amount": "-1.00"})
        self.assertEqual(response.status_code, 403)
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.label, "Courses fictives")
        self.assertEqual(self.expense.amount, Decimal("-42.50"))

    def test_delete_is_refused(self) -> None:
        url = reverse("admin:budget_transaction_delete", args=[self.expense.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(Transaction.objects.filter(pk=self.expense.pk).exists())

    def test_running_balance_ignores_period_filter(self) -> None:
        rows = self.listed(period="2026-12")
        self.assertEqual([tx.pk for tx in rows], [self.expense.pk])
        self.assertEqual(str(rows[0].running_balance), "457.50")
        response = self.client.get(CHANGELIST_URL, {"period": "2026-12"})
        self.assertContains(response, "457,50\u00a0€")

    def test_reversed_filter(self) -> None:
        [reversal] = reverse_transaction(self.expense, date=date(2026, 12, 9))
        self.assertEqual([tx.pk for tx in self.listed(reversed="yes")], [self.expense.pk])
        self.assertEqual(
            {tx.pk for tx in self.listed(reversed="no")}, {self.income.pk, reversal.pk}
        )

    def test_search_by_label(self) -> None:
        self.assertEqual([tx.pk for tx in self.listed(q="Salaire")], [self.income.pk])


class TransactionAddTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.account = make_account()
        cls.alice = make_member("alice", first_name="Alice")

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def post(self, **overrides: object):
        """POST a valid variable expense of 42.50; overrides change any field."""
        data: dict[str, object] = {
            "transaction_type": TransactionType.EXPENSE_VARIABLE,
            "account": self.account.pk,
            "entered_amount": "42.50",
            "date": "2026-12-08",
            "period": "",
            "label": "Courses fictives",
            "category": "",
            "income_type": "",
            "notes": "",
        }
        data.update(overrides)
        return self.client.post(ADD_URL, data)

    def form_errors(self, response) -> dict[str, list[str]]:
        self.assertEqual(response.status_code, 200)
        return response.context["adminform"].form.errors

    def test_add_page_offers_entry_types_only(self) -> None:
        response = self.client.get(ADD_URL)
        choices = response.context["adminform"].form.fields["transaction_type"].choices
        self.assertEqual(
            {value for value, _ in choices if value},
            {
                TransactionType.INCOME,
                TransactionType.EXPENSE_FIXED,
                TransactionType.EXPENSE_VARIABLE,
            },
        )

    def test_expense_is_stored_negative(self) -> None:
        response = self.post(concerned_members=[self.alice.pk])
        self.assertRedirects(response, CHANGELIST_URL)
        tx = Transaction.objects.get()
        self.assertEqual(str(tx.amount), "-42.50")
        self.assertEqual(tx.period, "2026-12")
        self.assertEqual(list(tx.members.all()), [self.alice])
        detail = self.client.get(reverse("admin:budget_transaction_change", args=[tx.pk]))
        self.assertContains(detail, "Alice")

    def test_income_keeps_positive_amount_and_given_period(self) -> None:
        self.post(
            transaction_type=TransactionType.INCOME,
            entered_amount="800.00",
            date="2026-12-30",
            period="2027-01",
            label="Salaire fictif",
        )
        tx = Transaction.objects.get()
        self.assertEqual(str(tx.amount), "800.00")
        self.assertEqual(tx.period, "2027-01")

    def test_zero_or_negative_amount_is_refused(self) -> None:
        for amount in ["0", "-42.50"]:
            with self.subTest(amount=amount):
                errors = self.form_errors(self.post(entered_amount=amount))
                self.assertEqual(errors["entered_amount"], [AMOUNT_NOT_POSITIVE_MESSAGE])
        self.assertFalse(Transaction.objects.exists())

    def test_other_types_are_refused(self) -> None:
        for transaction_type in [
            TransactionType.OPENING_BALANCE,
            TransactionType.INTERNAL_TRANSFER,
            TransactionType.REVERSAL,
        ]:
            with self.subTest(transaction_type=transaction_type):
                errors = self.form_errors(self.post(transaction_type=transaction_type))
                self.assertIn("transaction_type", errors)
        self.assertFalse(Transaction.objects.exists())

    def test_invalid_period_is_refused(self) -> None:
        errors = self.form_errors(self.post(period="2026-13"))
        self.assertIn("period", errors)
        self.assertFalse(Transaction.objects.exists())

    def test_history_points_to_the_new_row(self) -> None:
        self.post()
        self.assertEqual(LogEntry.objects.get().object_id, str(Transaction.objects.get().pk))


class TransactionReverseActionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.account = make_account()
        cls.savings = make_account(name="Livret fictif")
        cls.expense = make_transaction(cls.account)  # -42.50

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def run_action(self, *transactions: Transaction) -> list[str]:
        """Run the reverse action on the given rows; return the messages shown."""
        response = self.client.post(
            CHANGELIST_URL,
            {"action": "reverse_selected", "_selected_action": [tx.pk for tx in transactions]},
        )
        self.assertEqual(response.status_code, 302)
        return [str(message) for message in get_messages(response.wsgi_request)]

    def reversals(self) -> list[Transaction]:
        return list(
            Transaction.objects.filter(transaction_type=TransactionType.REVERSAL).order_by("id")
        )

    def test_action_reverses_the_row(self) -> None:
        shown = self.run_action(self.expense)
        [reversal] = self.reversals()
        self.assertEqual(reversal.reversed_transaction, self.expense)
        self.assertEqual(str(reversal.amount), "42.50")
        self.assertEqual(shown, ["1 contre-passation(s) créée(s)."])

    def test_transfer_legs_are_reversed_once(self) -> None:
        debit, credit = create_internal_transfer(
            source_account=self.account,
            destination_account=self.savings,
            amount=Decimal("100.00"),
            date=date(2026, 12, 8),
            label="Virement fictif",
        )
        shown = self.run_action(debit, credit)
        self.assertEqual(
            {reversal.reversed_transaction_id for reversal in self.reversals()},
            {debit.pk, credit.pk},
        )
        self.assertEqual(shown, ["2 contre-passation(s) créée(s)."])

    def test_refusals_are_reported_without_blocking_others(self) -> None:
        [first_reversal] = reverse_transaction(self.expense)
        other = make_transaction(self.account, label="Autre dépense fictive")
        shown = self.run_action(self.expense, first_reversal, other)
        self.assertEqual(len(self.reversals()), 2)  # the first one, and other's
        self.assertIn(f"{self.expense} : {ALREADY_REVERSED_MESSAGE}", shown)
        self.assertIn(f"{first_reversal} : {REVERSAL_OF_REVERSAL_MESSAGE}", shown)
        self.assertIn("1 contre-passation(s) créée(s).", shown)

    def test_action_needs_add_permission(self) -> None:
        viewer = User.objects.create_user(username="lecteur", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_transaction"))
        self.client.force_login(viewer)
        self.client.post(
            CHANGELIST_URL,
            {"action": "reverse_selected", "_selected_action": [self.expense.pk]},
        )
        self.assertEqual(self.reversals(), [])


class TransactionDocumentsColumnTests(ChangelistMixin, TemporaryMediaTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        account = make_account()
        cls.with_receipt = make_transaction(account)
        cls.without_receipt = make_transaction(account, label="Sans justificatif fictif")
        cls.receipt = make_document(title="Ticket fictif")
        attach_documents(cls.with_receipt, [cls.receipt])

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def test_column_links_to_the_documents(self) -> None:
        response = self.client.get(CHANGELIST_URL)
        self.assertContains(
            response, reverse("admin:documents_document_change", args=[self.receipt.pk])
        )
        self.assertContains(response, "Ticket fictif")

    def test_documents_filter(self) -> None:
        self.assertEqual([tx.pk for tx in self.listed(documents="yes")], [self.with_receipt.pk])
        self.assertEqual([tx.pk for tx in self.listed(documents="no")], [self.without_receipt.pk])

    def test_row_with_two_documents_is_listed_once(self) -> None:
        attach_documents(self.with_receipt, [make_document(title="Facture fictive")])
        self.assertEqual([tx.pk for tx in self.listed(documents="yes")], [self.with_receipt.pk])


class TransactionAttachDocumentTests(TemporaryMediaTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.tx = make_transaction(make_account())  # 2026-12-08, period 2026-12
        cls.url = reverse("admin:budget_transaction_attach_document", args=[cls.tx.pk])

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def test_column_offers_the_attach_link(self) -> None:
        self.assertContains(self.client.get(CHANGELIST_URL), self.url)

    def test_form_is_prefilled_from_the_transaction(self) -> None:
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(form["title"].value(), "Courses fictives")
        self.assertEqual(form["period"].value(), "2026-12")

    def test_upload_creates_and_links_the_document(self) -> None:
        response = self.client.post(
            self.url, {"title": "Ticket fictif", "period": "2026-12", "file": upload()}
        )
        self.assertRedirects(response, CHANGELIST_URL)
        document = Document.objects.get()
        self.assertEqual(list(self.tx.documents.all()), [document])
        self.assertEqual(document.uploaded_by, self.admin_user)

    def test_invalid_file_is_refused_in_the_form(self) -> None:
        response = self.client.post(
            self.url, {"title": "Fichier fictif", "period": "2026-12", "file": upload("script.exe")}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("file", response.context["form"].errors)
        self.assertFalse(Document.objects.exists())

    def test_attach_needs_both_permissions(self) -> None:
        viewer = User.objects.create_user(username="lecteur", is_staff=True)
        viewer.user_permissions.add(
            Permission.objects.get(codename="view_transaction"),
            Permission.objects.get(codename="add_transaction"),
        )
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertNotContains(self.client.get(CHANGELIST_URL), "+ Joindre un justificatif")
