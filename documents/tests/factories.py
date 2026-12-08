"""Factories of fictitious data for the document tests (never real data)."""
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from documents.models import Document


def upload(filename: str = "quittance.pdf", content: bytes = b"contenu fictif") -> SimpleUploadedFile:
    """Return a small in-memory upload; tests that read files back pass their own content."""
    return SimpleUploadedFile(filename, content)


def make_document(**overrides: object) -> Document:
    """Insert a fictitious document (without period) uploaded by a test user."""
    fields: dict[str, object] = {"title": "Quittance fictive", "file": upload()}
    fields.update(overrides)
    if "uploaded_by" not in fields:
        fields["uploaded_by"] = get_user_model().objects.get_or_create(
            username="depositaire"
        )[0]
    return Document.objects.create(**fields)
