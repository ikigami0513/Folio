"""Write services of the ledger.

The admin, the dashboard and forms never write ``Transaction`` rows or their
links themselves: they call these functions (docs/SPEC.md section 4). Creation,
transfer and reversal services join this module in the next ROADMAP step.
"""
import logging
from collections.abc import Iterable

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction

from budget.models import Transaction
from documents.models import Document

logger = logging.getLogger(__name__)

TRANSACTION_NOT_SAVED_MESSAGE = (
    "Un justificatif ne peut être rattaché qu'à une transaction enregistrée."
)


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
