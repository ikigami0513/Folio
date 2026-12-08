"""Household document vault, agnostic of every business app.

``documents`` knows no business app: no document type, no foreign key to
``budget`` or any other app, no ``GenericForeignKey``. A consuming model links
documents with its own ``ManyToManyField("documents.Document")``, and documents
are classified with free ``DocumentTag`` labels.

Orphan files are accepted in V1: deleting a ``Document`` or replacing its file
leaves the old file on disk (Django never deletes files by itself).
"""
import uuid
from pathlib import PurePath

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models

from common.validators import validate_period

# No "svg": an SVG may embed JavaScript that would run with the admin session.
ALLOWED_EXTENSIONS = ["pdf", "jpg", "jpeg", "png", "webp", "dxf", "stl", "md", "txt"]


def document_upload_path(instance: "Document", filename: str) -> str:
    """Return the storage path of a new upload, relative to ``MEDIA_ROOT``.

    ``documents/<YYYY>/<MM>/<uuid8><ext>`` when the document has a period,
    ``documents/general/<uuid8><ext>`` otherwise. The original name is dropped
    (it may hold personal data or awkward characters; the title describes the
    file) and the extension is lowercased. The path is fixed at upload: changing
    ``period`` later does not move the file.

    Migrations reference this function by its import path: never rename or move it.
    """
    extension = PurePath(filename).suffix.lower()
    name = f"{uuid.uuid4().hex[:8]}{extension}"
    if not instance.period:
        return f"documents/general/{name}"
    # objects.create() skips field validators: an unchecked period must never
    # shape a directory name.
    validate_period(instance.period)
    year, month = instance.period.split("-")
    return f"documents/{year}/{month}/{name}"


class DocumentTag(models.Model):
    """Free label (bank file, rent receipt, invoice, plan...) used to sort documents.

    Tags replace any hard-coded document type, so ``documents`` never depends on
    a business domain.
    """

    name = models.CharField("nom", max_length=80, unique=True)
    slug = models.SlugField("identifiant", max_length=90, unique=True)

    class Meta:
        verbose_name = "étiquette"
        verbose_name_plural = "étiquettes"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Document(models.Model):
    """A stored file of the household, linkable to any business model.

    ``uploaded_by`` is ``PROTECT``: deleting a login account must never delete
    the documents it uploaded, some of which back ledger transactions.
    """

    title = models.CharField("titre", max_length=200)
    file = models.FileField(
        "fichier",
        upload_to=document_upload_path,
        validators=[FileExtensionValidator(allowed_extensions=ALLOWED_EXTENSIONS)],
    )
    period = models.CharField(
        "période",
        max_length=7,
        blank=True,
        db_index=True,
        validators=[validate_period],
        help_text=(
            "Mois concerné au format AAAA-MM ; à laisser vide pour un document "
            "intemporel (bail, contrat, plan)."
        ),
    )
    tags = models.ManyToManyField(
        DocumentTag, blank=True, related_name="documents", verbose_name="étiquettes"
    )
    notes = models.TextField("notes", blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_documents",
        verbose_name="déposé par",
    )
    uploaded_at = models.DateTimeField("déposé le", auto_now_add=True)

    class Meta:
        verbose_name = "document"
        verbose_name_plural = "documents"
        ordering = ["-uploaded_at"]

    def __str__(self) -> str:
        return self.title
