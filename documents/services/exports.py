"""Export of the document vault as a ZIP archive built in memory.

The archive is built entirely in memory (``BytesIO``): acceptable for the
volume of a two-person household; streaming is out of scope for V1.
"""
import logging
import shutil
import zipfile
from io import BytesIO
from pathlib import PurePath

from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.text import slugify

from common.validators import validate_period
from documents.models import Document

logger = logging.getLogger(__name__)

GENERAL_FOLDER = "general"
FALLBACK_NAME = "document"
MISSING_FILE_MESSAGE = "Fichier introuvable sur le disque pour le document « %(title)s »."


def _archive_name(document: Document, used: set[str]) -> str:
    """Return a free ``<period or general>/<cleaned title><ext>`` name and reserve it.

    ``slugify`` keeps only ASCII letters, digits, "-" and "_": no "/" nor "..",
    so no entry can escape its folder when extracted. The stored period is
    revalidated: ``QuerySet.update()`` may have written it unchecked. On a
    collision, ``_2``, ``_3``... are tried until a free name is found (a title
    may itself end in ``_2``).
    """
    if document.period:
        validate_period(document.period)
    folder = document.period or GENERAL_FOLDER
    stem = slugify(document.title) or FALLBACK_NAME
    extension = PurePath(document.file.name).suffix.lower()
    candidate = f"{folder}/{stem}{extension}"
    suffix = 2
    while candidate in used:
        candidate = f"{folder}/{stem}_{suffix}{extension}"
        suffix += 1
    used.add(candidate)
    return candidate


def build_documents_zip(documents: QuerySet[Document]) -> BytesIO:
    """Return a ZIP archive of the given documents, positioned at its start.

    Documents are taken oldest first (``uploaded_at``, then ``pk``), so the
    oldest keeps the unsuffixed name and the same export always gives the same
    names. Each entry carries its upload date (local time). A file missing from
    disk raises ``ValidationError``: an evidence file must never be silently
    incomplete.
    """
    buffer = BytesIO()
    used: set[str] = set()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for document in documents.order_by("uploaded_at", "pk"):
            entry = zipfile.ZipInfo(
                _archive_name(document, used),
                date_time=timezone.localtime(document.uploaded_at).timetuple()[:6],
            )
            entry.compress_type = zipfile.ZIP_DEFLATED
            try:
                source = document.file.open("rb")
            except FileNotFoundError as error:
                raise ValidationError(
                    MISSING_FILE_MESSAGE, params={"title": document.title}
                ) from error
            with source, archive.open(entry, "w") as target:
                shutil.copyfileobj(source, target)
    buffer.seek(0)
    logger.info("ZIP archive built with %s documents", len(used))
    return buffer
