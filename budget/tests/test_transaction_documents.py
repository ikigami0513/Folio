"""Axis 6 (docs/SPEC.md section 6): linking vault documents to budget models.

A receipt can be attached to a transaction at any time without touching the
ledger row; once attached, the link can never be removed nor changed, and the
document can no longer be deleted (``TransactionDocument``). Links of members
and accounts are plain automatic tables, deleted with the document.

Tests insert real (fictitious) files: they use a temporary MEDIA_ROOT.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.db import transaction as db_transaction
from django.db.models import ProtectedError
from django.test.utils import CaptureQueriesContext

from budget.models import (
    TRANSACTION_DOCUMENTS_LOCKED_MESSAGE,
    Transaction,
    TransactionDocument,
    TransactionType,
)
from budget.services.transactions import (
    TRANSACTION_NOT_SAVED_MESSAGE,
    attach_documents,
    attach_new_document,
)
from budget.tests.factories import make_account, make_member, make_transaction
from documents.models import Document
from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload


class AttachDocumentsTests(TemporaryMediaTestCase):
    def setUp(self) -> None:
        self.tx = make_transaction(make_account())
        self.receipt = make_document(title="Ticket fictif")
        self.other = make_document(title="Facture fictive")

    def stored_row(self) -> dict[str, object]:
        return Transaction.objects.values().get(pk=self.tx.pk)

    def test_attach_leaves_ledger_row_unchanged(self) -> None:
        before = self.stored_row()
        with CaptureQueriesContext(connection) as queries:
            attach_documents(self.tx, [self.receipt])
        self.assertFalse(
            [q["sql"] for q in queries if q["sql"].startswith("UPDATE")]
        )
        self.assertEqual(self.stored_row(), before)
        self.assertEqual(list(self.tx.documents.all()), [self.receipt])

    def test_attach_in_several_calls(self) -> None:
        attach_documents(self.tx, [self.receipt])
        attach_documents(self.tx, [self.other])
        self.assertEqual(set(self.tx.documents.all()), {self.receipt, self.other})

    def test_attach_same_document_twice_is_ignored(self) -> None:
        attach_documents(self.tx, [self.receipt])
        attach_documents(self.tx, [self.receipt])
        self.assertEqual(TransactionDocument.objects.count(), 1)

    def test_attach_accepts_a_generator(self) -> None:
        attach_documents(self.tx, (doc for doc in [self.receipt, self.other]))
        self.assertEqual(TransactionDocument.objects.count(), 2)

    def test_document_lists_its_transactions(self) -> None:
        attach_documents(self.tx, [self.receipt])
        self.assertEqual(list(self.receipt.transactions.all()), [self.tx])

    def test_attach_to_unsaved_transaction_fails(self) -> None:
        unsaved = Transaction(
            date=self.tx.date,
            label="Non enregistrée",
            amount=self.tx.amount,
            transaction_type=TransactionType.EXPENSE_VARIABLE,
            account=self.tx.account,
        )
        with self.assertRaisesMessage(ValidationError, TRANSACTION_NOT_SAVED_MESSAGE):
            attach_documents(unsaved, [self.receipt])
        self.assertEqual(TransactionDocument.objects.count(), 0)


class TransactionDocumentsImmutabilityTests(TemporaryMediaTestCase):
    def setUp(self) -> None:
        self.tx = make_transaction(make_account())
        self.receipt = make_document(title="Ticket fictif")
        self.other = make_document(title="Facture fictive")
        attach_documents(self.tx, [self.receipt])

    def assertLinksUnchanged(self) -> None:
        self.assertEqual(list(self.tx.documents.all()), [self.receipt])
        self.assertEqual(TransactionDocument.objects.count(), 1)

    def test_remove_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.documents.remove(self.receipt)
        self.assertLinksUnchanged()

    def test_remove_from_document_side_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.receipt.transactions.remove(self.tx)
        self.assertLinksUnchanged()

    def test_clear_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.documents.clear()
        self.assertLinksUnchanged()

    def test_set_that_drops_a_document_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.documents.set([self.other])
        self.assertLinksUnchanged()

    def test_link_rows_cannot_be_updated(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            TransactionDocument.objects.update(document=self.other)
        self.assertLinksUnchanged()

    def test_link_row_cannot_be_saved_again(self) -> None:
        link = TransactionDocument.objects.get()
        link.document = self.other
        with self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE):
            link.save()
        self.assertLinksUnchanged()

    def test_link_row_cannot_be_deleted(self) -> None:
        with self.assertRaisesMessage(ValidationError, TRANSACTION_DOCUMENTS_LOCKED_MESSAGE):
            TransactionDocument.objects.get().delete()
        self.assertLinksUnchanged()

    def test_linked_document_cannot_be_deleted(self) -> None:
        with self.assertRaises(ProtectedError), db_transaction.atomic():
            self.receipt.delete()
        self.assertTrue(Document.objects.filter(pk=self.receipt.pk).exists())
        self.assertLinksUnchanged()

    def test_unlinked_document_can_be_deleted(self) -> None:
        self.other.delete()
        self.assertFalse(Document.objects.filter(pk=self.other.pk).exists())


class ReferenceDocumentsTests(TemporaryMediaTestCase):
    def setUp(self) -> None:
        self.member = make_member("alice")
        self.account = make_account()
        self.document = make_document(title="RIB fictif")

    def test_member_and_account_documents(self) -> None:
        self.member.documents.add(self.document)
        self.account.documents.add(self.document)
        self.assertEqual(list(self.document.household_members.all()), [self.member])
        self.assertEqual(list(self.document.bank_accounts.all()), [self.account])

    def test_links_can_be_removed(self) -> None:
        self.account.documents.add(self.document)
        self.account.documents.remove(self.document)
        self.assertFalse(self.account.documents.exists())

    def test_deleting_document_deletes_its_reference_links(self) -> None:
        self.member.documents.add(self.document)
        self.account.documents.add(self.document)
        self.document.delete()
        self.assertFalse(self.member.documents.exists())
        self.assertFalse(self.account.documents.exists())


class AttachNewDocumentTests(TemporaryMediaTestCase):
    def setUp(self) -> None:
        self.tx = make_transaction(make_account())
        self.user = get_user_model().objects.create_user(username="deposant")

    def test_document_is_created_and_linked(self) -> None:
        before = Transaction.objects.values().get(pk=self.tx.pk)
        document = attach_new_document(
            self.tx, title="Ticket fictif", file=upload(), uploaded_by=self.user, period="2026-12"
        )
        self.assertEqual(list(self.tx.documents.all()), [document])
        self.assertEqual(document.uploaded_by, self.user)
        self.assertEqual(document.period, "2026-12")
        self.assertEqual(Transaction.objects.values().get(pk=self.tx.pk), before)

    def test_invalid_document_writes_nothing(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            attach_new_document(
                self.tx, title="Fichier fictif", file=upload("script.exe"), uploaded_by=self.user
            )
        self.assertIn("file", caught.exception.message_dict)
        self.assertFalse(Document.objects.exists())
        self.assertFalse(TransactionDocument.objects.exists())

    def test_unsaved_transaction_writes_nothing(self) -> None:
        unsaved = Transaction(account=self.tx.account)
        with self.assertRaisesMessage(ValidationError, TRANSACTION_NOT_SAVED_MESSAGE):
            attach_new_document(
                unsaved, title="Ticket fictif", file=upload(), uploaded_by=self.user
            )
        self.assertFalse(Document.objects.exists())
