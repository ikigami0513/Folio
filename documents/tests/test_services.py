"""Service create_document: full validation before any write, tags.

Uploads go to a temporary MEDIA_ROOT (TemporaryMediaTestCase), never to media/.
"""
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from common.validators import PERIOD_FORMAT_MESSAGE
from documents.models import Document, DocumentTag
from documents.services.documents import create_document
from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import upload

LOGGER_NAME = "documents.services.documents"


def stored_files() -> set[str]:
    """Return the paths, relative to MEDIA_ROOT, of every file stored there."""
    root = Path(settings.MEDIA_ROOT)
    return {str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()}


class CreateDocumentTests(TemporaryMediaTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = get_user_model().objects.create_user(username="depositaire")
        cls.receipt = DocumentTag.objects.create(name="Quittance", slug="quittance")
        cls.bank = DocumentTag.objects.create(name="Dossier banque", slug="dossier-banque")

    def test_creates_document_with_period_and_tags(self) -> None:
        with self.assertLogs(LOGGER_NAME, "INFO"):
            document = create_document(
                title="Quittance fictive",
                file=upload(),
                uploaded_by=self.user,
                period="2026-12",
                notes="Note fictive",
                tags=[self.receipt, self.bank],
            )
        document.refresh_from_db()
        self.assertEqual(document.uploaded_by, self.user)
        self.assertEqual(document.notes, "Note fictive")
        self.assertRegex(document.file.name, r"\Adocuments/2026/12/[0-9a-f]{8}\.pdf\Z")
        self.assertIn(document.file.name, stored_files())
        self.assertQuerySetEqual(document.tags.all(), [self.bank, self.receipt])

    def test_creates_document_without_period_nor_tags(self) -> None:
        with self.assertLogs(LOGGER_NAME, "INFO"):
            document = create_document(
                title="Bail fictif", file=upload("bail.pdf"), uploaded_by=self.user
            )
        self.assertRegex(document.file.name, r"\Adocuments/general/[0-9a-f]{8}\.pdf\Z")
        self.assertFalse(document.tags.exists())

    def assert_refused_before_any_write(self, field: str, **overrides: object) -> ValidationError:
        """Call the service with invalid data; nothing must reach the base nor the disk."""
        files_before = stored_files()
        arguments: dict[str, object] = {
            "title": "Document fictif",
            "file": upload(),
            "uploaded_by": self.user,
        }
        arguments.update(overrides)
        with self.assertRaises(ValidationError) as caught:
            create_document(**arguments)
        self.assertIn(field, caught.exception.message_dict)
        self.assertFalse(Document.objects.exists())
        self.assertEqual(stored_files(), files_before)
        return caught.exception

    def test_forbidden_extension_refused(self) -> None:
        self.assert_refused_before_any_write("file", file=upload("script.sh"))

    def test_invalid_period_refused(self) -> None:
        error = self.assert_refused_before_any_write("period", period="2026-13")
        self.assertEqual(error.message_dict["period"], [PERIOD_FORMAT_MESSAGE])

    def test_blank_title_refused(self) -> None:
        self.assert_refused_before_any_write("title", title="")
