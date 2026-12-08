"""Axis 1 of the spec (section 6): the ledger is append-only.

Every path that could rewrite or erase a ``Transaction`` must fail, and the row
in the database must stay exactly as it was. The member links of a transaction
(``TransactionMember``) follow the same rule.

Each failing call is wrapped in ``db_transaction.atomic()``: several Django
methods (``bulk_update()``, the many-to-many manager) open an atomic block
without savepoint, and an exception inside it would otherwise break the
transaction of the whole test.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import ProtectedError
from django.test import TestCase

from budget.models import (
    TRANSACTION_BULK_CREATE_MESSAGE,
    TRANSACTION_IMMUTABLE_MESSAGE,
    TRANSACTION_MEMBERS_LOCKED_MESSAGE,
    HouseholdMember,
    Transaction,
    TransactionMember,
    TransactionType,
)
from budget.tests.factories import make_account, make_member, make_transaction


class TransactionImmutabilityTests(TestCase):
    def setUp(self) -> None:
        self.account = make_account()
        self.tx = make_transaction(self.account)
        self.snapshot = self.stored_row()

    def stored_row(self) -> dict[str, object]:
        """Every column of the transaction, as read back from the database."""
        return Transaction.objects.filter(pk=self.tx.pk).values().get()

    def assertLedgerUnchanged(self) -> None:
        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(self.stored_row(), self.snapshot)

    def test_save_on_saved_instance_fails(self) -> None:
        self.tx.label = "Libellé modifié"
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.save()
        self.assertLedgerUnchanged()

    def test_save_on_reloaded_instance_fails(self) -> None:
        reloaded = Transaction.objects.get(pk=self.tx.pk)
        reloaded.amount = Decimal("-1.00")
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            reloaded.save()
        self.assertLedgerUnchanged()

    def test_new_instance_cannot_overwrite_existing_pk(self) -> None:
        clone = Transaction(
            pk=self.tx.pk,
            account=self.account,
            date=self.tx.date,
            label="Écrasement",
            amount=Decimal("-1.00"),
            transaction_type=TransactionType.EXPENSE_VARIABLE,
        )
        with self.assertRaises(ValidationError), db_transaction.atomic():
            clone.save()
        self.assertLedgerUnchanged()

    def test_delete_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.delete()
        self.assertLedgerUnchanged()

    def test_queryset_update_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            Transaction.objects.filter(pk=self.tx.pk).update(label="Libellé modifié")
        self.assertLedgerUnchanged()

    def test_queryset_delete_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            Transaction.objects.all().delete()
        self.assertLedgerUnchanged()

    def test_bulk_update_fails(self) -> None:
        self.tx.label = "Libellé modifié"
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            Transaction.objects.bulk_update([self.tx], ["label"])
        self.assertLedgerUnchanged()

    def test_related_manager_update_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            self.account.transactions.update(amount=Decimal("0.00"))
        self.assertLedgerUnchanged()

    def test_base_manager_update_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_IMMUTABLE_MESSAGE),
            db_transaction.atomic(),
        ):
            Transaction._base_manager.filter(pk=self.tx.pk).update(label="Libellé modifié")
        self.assertLedgerUnchanged()

    def test_bulk_create_fails(self) -> None:
        extra = Transaction(
            account=self.account,
            date=self.tx.date,
            period="2026-12",
            label="Insertion en masse",
            amount=Decimal("-1.00"),
            transaction_type=TransactionType.EXPENSE_VARIABLE,
        )
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_BULK_CREATE_MESSAGE),
            db_transaction.atomic(),
        ):
            Transaction.objects.bulk_create([extra])
        self.assertLedgerUnchanged()

    def test_account_with_transactions_cannot_be_deleted(self) -> None:
        with self.assertRaises(ProtectedError), db_transaction.atomic():
            self.account.delete()
        self.assertLedgerUnchanged()


class TransactionMembersImmutabilityTests(TestCase):
    def setUp(self) -> None:
        self.alice = make_member("alice")
        self.bob = make_member("bob")
        self.tx = make_transaction(make_account())
        self.tx.members.set([self.alice])

    def assertMembersUnchanged(self) -> None:
        self.assertEqual(list(self.tx.members.all()), [self.alice])
        self.assertEqual(TransactionMember.objects.count(), 1)

    def test_members_are_written_at_creation(self) -> None:
        self.assertMembersUnchanged()

    def test_several_members_written_in_one_call(self) -> None:
        shared = make_transaction(self.tx.account)
        shared.members.add(self.alice, self.bob)
        self.assertEqual(set(shared.members.all()), {self.alice, self.bob})

    def test_add_after_creation_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.members.add(self.bob)
        self.assertMembersUnchanged()

    def test_add_from_member_side_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.bob.transactions.add(self.tx)
        self.assertMembersUnchanged()

    def test_remove_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.members.remove(self.alice)
        self.assertMembersUnchanged()

    def test_clear_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.members.clear()
        self.assertMembersUnchanged()

    def test_set_to_other_members_fails(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            self.tx.members.set([self.bob])
        self.assertMembersUnchanged()

    def test_link_rows_cannot_be_updated(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            TransactionMember.objects.update(member=self.bob)
        self.assertMembersUnchanged()

    def test_link_row_cannot_be_deleted(self) -> None:
        with (
            self.assertRaisesMessage(ValidationError, TRANSACTION_MEMBERS_LOCKED_MESSAGE),
            db_transaction.atomic(),
        ):
            TransactionMember.objects.get().delete()
        self.assertMembersUnchanged()

    def test_member_with_transactions_cannot_be_deleted(self) -> None:
        with self.assertRaises(ProtectedError), db_transaction.atomic():
            self.alice.delete()
        self.assertMembersUnchanged()

    def test_member_without_transactions_can_be_deleted(self) -> None:
        self.bob.delete()
        self.assertFalse(HouseholdMember.objects.filter(pk=self.bob.pk).exists())
