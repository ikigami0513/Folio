"""Write services of the ledger.

The admin, the dashboard and forms never write ``Transaction`` rows or their
links themselves: they call these functions (docs/SPEC.md section 4). Each one
validates its inputs, writes in one ``transaction.atomic()`` and raises
``ValidationError`` with a French message, displayable as-is.
"""
import datetime
import logging
import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils import timezone

from budget.models import (
    AMOUNT_NOT_POSITIVE_MESSAGE,
    BankAccount,
    ExpenseCategory,
    HouseholdMember,
    IncomeType,
    Transaction,
    TransactionType,
)
from django.contrib.auth.models import AbstractUser
from django.core.files import File

from documents.models import Document, DocumentTag
from documents.services.documents import create_document

logger = logging.getLogger(__name__)

TRANSACTION_NOT_SAVED_MESSAGE = (
    "Un justificatif ne peut être rattaché qu'à une transaction enregistrée."
)
ENTRY_TYPE_NOT_ALLOWED_MESSAGE = (
    "Seuls les revenus et les dépenses se saisissent ici : le solde initial, le "
    "virement interne et la contre-passation ont chacun leur propre opération."
)
REVERSAL_NOT_SAVED_MESSAGE = "Seule une transaction enregistrée peut être annulée."
REVERSAL_OF_REVERSAL_MESSAGE = (
    "Une contre-passation ne peut pas être annulée : saisissez de nouveau "
    "l'opération d'origine."
)
ALREADY_REVERSED_MESSAGE = (
    "Cette opération a déjà été annulée par une contre-passation."
)
REVERSAL_LABEL_PREFIX = "Annulation : "
OPENING_BALANCE_EXISTS_MESSAGE = (
    "Ce compte a déjà un solde initial : annulez-le par une contre-passation "
    "avant d'en saisir un autre."
)
TRANSFER_SAME_ACCOUNT_MESSAGE = (
    "Les comptes source et destination d'un virement doivent être différents."
)

# Types a user enters by hand; the others have a dedicated service with its own rules.
# Public: the admin entry form offers exactly these types.
ENTRY_TYPES = frozenset(
    {
        TransactionType.INCOME,
        TransactionType.EXPENSE_FIXED,
        TransactionType.EXPENSE_VARIABLE,
    }
)


def _insert(*, members: Iterable[HouseholdMember] = (), **fields: Any) -> Transaction:
    """Insert one validated ledger row, then write its members in a single call.

    Must run inside the caller's ``transaction.atomic()``: members can only be
    written once, right after the insert (``TransactionMember``), and if that
    write fails the row must be rolled back with it.
    """
    tx = Transaction.objects.create(**fields)
    tx.members.set(members)
    return tx


def create_transaction(
    *,
    account: BankAccount,
    transaction_type: str,
    amount: Decimal,
    date: datetime.date,
    label: str,
    period: str = "",
    category: ExpenseCategory | None = None,
    income_type: IncomeType | None = None,
    members: Iterable[HouseholdMember] = (),
    notes: str = "",
) -> Transaction:
    """Record an income or an expense entered by hand, and return it.

    The user always types a positive amount; the sign comes from the type
    (credit for an income, debit for an expense), so a wrong sign can never be
    typed. A zero or negative amount is refused rather than silently flipped.

    Opening balances, internal transfers and reversals are refused here: each
    has its own service, which enforces rules this path would bypass (a single
    opening balance per account, two transfer legs, an exact reversal). An
    empty ``period`` is derived from ``date`` by ``Transaction.clean()``.

    Raises ``ValidationError`` with a French message, displayable as-is.
    """
    if transaction_type not in ENTRY_TYPES:
        raise ValidationError(ENTRY_TYPE_NOT_ALLOWED_MESSAGE)
    if amount <= 0:
        raise ValidationError(AMOUNT_NOT_POSITIVE_MESSAGE)
    signed_amount = amount if transaction_type == TransactionType.INCOME else -amount
    with db_transaction.atomic():
        tx = _insert(
            account=account,
            transaction_type=transaction_type,
            amount=signed_amount,
            date=date,
            period=period,
            label=label,
            category=category,
            income_type=income_type,
            notes=notes,
            members=members,
        )
    logger.info(
        "Transaction %s (%s, %s) created on account %s",
        tx.pk,
        transaction_type,
        signed_amount,
        account.pk,
    )
    return tx


def has_opening_balance(account: BankAccount) -> bool:
    """Tell whether the account has an opening balance that is not reversed.

    The only definition of "already has an opening balance": the admin uses it
    to offer the opening balance fields, and ``create_opening_balance`` to
    refuse a second one.
    """
    return Transaction.objects.filter(
        account=account,
        transaction_type=TransactionType.OPENING_BALANCE,
        reversal__isnull=True,
    ).exists()


def create_opening_balance(
    *,
    account: BankAccount,
    amount: Decimal,
    date: datetime.date,
    label: str = "Solde initial",
    notes: str = "",
) -> Transaction:
    """Record the balance of an account before it was tracked here, and return it.

    The amount is stored as given: an account may start positive, at zero or
    overdrawn. An account has at most one opening balance that is not reversed;
    to change it, reverse it first (``reverse_transaction``), then create the
    new one. The check reads the database inside the atomic block, where
    ``transaction_mode = "IMMEDIATE"`` already holds the write lock, so two
    concurrent creations cannot both pass it.

    Raises ``ValidationError`` with a French message, displayable as-is.
    """
    with db_transaction.atomic():
        if has_opening_balance(account):
            raise ValidationError(OPENING_BALANCE_EXISTS_MESSAGE)
        tx = _insert(
            account=account,
            transaction_type=TransactionType.OPENING_BALANCE,
            amount=amount,
            date=date,
            label=label,
            notes=notes,
        )
    logger.info("Opening balance %s (%s) created on account %s", tx.pk, amount, account.pk)
    return tx


def create_internal_transfer(
    *,
    source_account: BankAccount,
    destination_account: BankAccount,
    amount: Decimal,
    date: datetime.date,
    label: str,
    period: str = "",
    notes: str = "",
) -> tuple[Transaction, Transaction]:
    """Move money between two household accounts, and return the (debit, credit) legs.

    A transfer is two ledger rows sharing one ``transfer_group_id``: ``-amount``
    on the source, ``+amount`` on the destination. Both are inserted in one
    ``transaction.atomic()``: if the second leg fails, the first is rolled back,
    so money never vanishes from one account without reaching the other. The
    group id is what lets ``reverse_transaction`` cancel both legs together.

    The user types a positive amount; zero or negative is refused rather than
    flipped. Analytics ignore transfers (docs/SPEC.md section 4.3): moving money
    is neither an income nor an expense of the household.

    Raises ``ValidationError`` with a French message, displayable as-is.
    """
    if source_account.pk == destination_account.pk:
        raise ValidationError(TRANSFER_SAME_ACCOUNT_MESSAGE)
    if amount <= 0:
        raise ValidationError(AMOUNT_NOT_POSITIVE_MESSAGE)
    common = {
        "transaction_type": TransactionType.INTERNAL_TRANSFER,
        "transfer_group_id": uuid.uuid4(),
        "date": date,
        "period": period,
        "label": label,
        "notes": notes,
    }
    with db_transaction.atomic():
        debit = _insert(account=source_account, amount=-amount, **common)
        credit = _insert(account=destination_account, amount=amount, **common)
    logger.info(
        "Internal transfer %s of %s from account %s to account %s",
        common["transfer_group_id"],
        amount,
        source_account.pk,
        destination_account.pk,
    )
    return debit, credit


def reverse_transaction(
    tx: Transaction, *, date: datetime.date | None = None, label: str = ""
) -> list[Transaction]:
    """Cancel a transaction by inserting its exact opposite, and return the reversals.

    The ledger is never edited: a mistake stays visible, cancelled by a
    ``REVERSAL`` row of opposite amount, on the same account and in the same
    period as the original (so the figures of that period are corrected, even
    when the reversal is dated later). For an internal transfer, both legs are
    reversed together: one leg alone would leave money appearing or vanishing.

    The "already reversed" check reads the database inside the atomic block,
    not ``hasattr(tx, "reversal")``, which may be stale on an instance loaded
    earlier. ``transaction_mode = "IMMEDIATE"`` takes the write lock when the
    block opens, so two concurrent reversals run one after the other.

    Reversals copy neither members, category nor ``transfer_group_id``: analytics
    ignore them, and a group id would mix them up with the transfer legs.

    Raises ``ValidationError`` with a French message, displayable as-is.
    """
    if tx.pk is None:
        raise ValidationError(REVERSAL_NOT_SAVED_MESSAGE)
    if tx.transaction_type == TransactionType.REVERSAL:
        raise ValidationError(REVERSAL_OF_REVERSAL_MESSAGE)
    reversal_date = date or timezone.localdate()
    with db_transaction.atomic():
        if tx.transfer_group_id is None:
            originals = [tx]
        else:
            originals = list(
                Transaction.objects.filter(
                    transfer_group_id=tx.transfer_group_id
                ).order_by("id")
            )
        if Transaction.objects.filter(reversed_transaction__in=originals).exists():
            raise ValidationError(ALREADY_REVERSED_MESSAGE)
        reversals = [
            _insert(
                account_id=original.account_id,
                transaction_type=TransactionType.REVERSAL,
                amount=-original.amount,
                date=reversal_date,
                period=original.period,
                label=(label or f"{REVERSAL_LABEL_PREFIX}{original.label}")[:200],
                reversed_transaction=original,
            )
            for original in originals
        ]
    logger.info(
        "Transactions %s reversed by %s",
        [original.pk for original in originals],
        [reversal.pk for reversal in reversals],
    )
    return reversals


def attach_documents(tx: Transaction, documents: Iterable[Document]) -> None:
    """Link receipts of the vault to an existing transaction, at any time.

    Only ``TransactionDocument`` rows are inserted: ``Transaction.save()`` is
    never called, so the ledger row stays exactly as it was. Links can be added
    in several calls; a document already linked is skipped by the many-to-many
    manager. Links are never removed (``TransactionDocument`` refuses it).

    Documents are created beforehand by ``documents.services.create_document``:
    ``budget`` never writes a ``Document`` itself (docs/ARCHITECTURE_MASTER.md
    section 3.2).

    Raises ``ValidationError`` with a French message, displayable as-is.
    """
    if tx.pk is None:
        raise ValidationError(TRANSACTION_NOT_SAVED_MESSAGE)
    documents = list(documents)
    with db_transaction.atomic():
        tx.documents.add(*documents)
    logger.info(
        "Documents %s attached to transaction %s",
        [document.pk for document in documents],
        tx.pk,
    )


def attach_new_document(
    tx: Transaction,
    *,
    title: str,
    file: File,
    uploaded_by: AbstractUser,
    period: str = "",
    notes: str = "",
    tags: Iterable[DocumentTag] = (),
) -> Document:
    """Store a new receipt in the vault and link it to an existing transaction, and return it.

    The document is created by the vault's own service (``create_document``):
    ``budget`` never writes a ``Document`` itself (docs/ARCHITECTURE_MASTER.md
    section 3.2). Both writes share one ``transaction.atomic()``: a receipt is
    never left in the vault without its link. The ledger row is untouched
    (``attach_documents`` only inserts a ``TransactionDocument``). If the link
    failed after the upload, the file would stay on disk (orphan files are
    accepted in V1).

    Raises ``ValidationError`` with French messages, displayable as-is.
    """
    if tx.pk is None:
        raise ValidationError(TRANSACTION_NOT_SAVED_MESSAGE)
    with db_transaction.atomic():
        document = create_document(
            title=title,
            file=file,
            uploaded_by=uploaded_by,
            period=period,
            notes=notes,
            tags=tags,
        )
        attach_documents(tx, [document])
    return document
