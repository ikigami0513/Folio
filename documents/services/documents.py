"""Public write services of the document vault.

Other apps never write a ``Document`` themselves (docs/ARCHITECTURE_MASTER.md
section 3.2): ``budget`` creates the receipt of a transaction through
``create_document`` and only then links it on its own side.
"""
import logging
from collections.abc import Iterable

from django.contrib.auth.models import AbstractUser
from django.core.files import File
from django.db import transaction

from documents.models import Document, DocumentTag

logger = logging.getLogger(__name__)


def create_document(
    *,
    title: str,
    file: File,
    uploaded_by: AbstractUser,
    period: str = "",
    notes: str = "",
    tags: Iterable[DocumentTag] = (),
) -> Document:
    """Validate, store and tag a new document, then return it.

    ``full_clean()`` runs before ``save()``: ``objects.create()`` skips field
    validators (allowed extension, period format, title length), and ``save()``
    writes the file to disk, so an invalid upload must be refused first.

    Row and tags are written in one ``transaction.atomic()``: a document never
    exists without the tags it was created with. If tagging fails after the
    save, the database is rolled back but the file stays on disk (orphan files
    are accepted in V1, docs/ARCHITECTURE_MASTER.md section 5.1).

    Raises ``ValidationError`` with French messages, displayable as-is.
    """
    document = Document(
        title=title, file=file, period=period, notes=notes, uploaded_by=uploaded_by
    )
    with transaction.atomic():
        document.full_clean()
        document.save()
        document.tags.set(tags)
    logger.info("Document %s created by user %s", document.pk, uploaded_by.pk)
    return document
