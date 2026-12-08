"""Models of the document vault: storage path, validation, tags.

Uploads go to a temporary MEDIA_ROOT (TemporaryMediaTestCase), never to media/.
"""
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from common.validators import PERIOD_FORMAT_MESSAGE
from documents.models import ALLOWED_EXTENSIONS, Document, DocumentTag
from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload


class DocumentUploadPathTests(TemporaryMediaTestCase):
    def test_path_with_period(self) -> None:
        document = make_document(period="2026-12")
        self.assertRegex(document.file.name, r"\Adocuments/2026/12/[0-9a-f]{8}\.pdf\Z")
        self.assertTrue(Path(settings.MEDIA_ROOT, document.file.name).is_file())

    def test_path_without_period(self) -> None:
        document = make_document()
        self.assertRegex(document.file.name, r"\Adocuments/general/[0-9a-f]{8}\.pdf\Z")

    def test_original_name_dropped_and_extension_lowercased(self) -> None:
        document = make_document(file=upload("Quittance Décembre.PDF"))
        self.assertRegex(document.file.name, r"\Adocuments/general/[0-9a-f]{8}\.pdf\Z")

    def test_changing_period_does_not_move_file(self) -> None:
        document = make_document()
        original_name = document.file.name
        document.period = "2026-12"
        document.save()
        document.refresh_from_db()
        self.assertEqual(document.file.name, original_name)

    def test_unchecked_period_never_shapes_a_path(self) -> None:
        # objects.create() skips field validators: the upload path checks itself.
        with self.assertRaises(ValidationError), transaction.atomic():
            make_document(period="../x")
        self.assertFalse(Document.objects.exists())


class DocumentValidationTests(TemporaryMediaTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = get_user_model().objects.create_user(username="depositaire")

    def build(self, filename: str = "quittance.pdf", **overrides: object) -> Document:
        """Return an unsaved document, for full_clean() only (nothing hits the disk)."""
        return Document(
            title="Quittance fictive", file=upload(filename), uploaded_by=self.user, **overrides
        )

    def test_allowed_extensions_accepted(self) -> None:
        for extension in ALLOWED_EXTENSIONS:
            with self.subTest(extension=extension):
                self.build(f"fichier.{extension}").full_clean()

    def test_other_extensions_refused(self) -> None:
        for filename in ["outil.exe", "script.sh", "dessin.svg", "page.html", "sans_extension"]:
            with self.subTest(filename=filename):
                with self.assertRaises(ValidationError) as caught:
                    self.build(filename).full_clean()
                self.assertIn("file", caught.exception.message_dict)

    def test_valid_or_empty_period_accepted(self) -> None:
        for period in ["2026-12", ""]:
            with self.subTest(period=period):
                self.build(period=period).full_clean()

    def test_invalid_period_refused(self) -> None:
        for period in ["2026-13", "2026-00", "2026-1", "26-12", "2026/12"]:
            with self.subTest(period=period):
                with self.assertRaises(ValidationError) as caught:
                    self.build(period=period).full_clean()
                self.assertEqual(caught.exception.message_dict["period"], [PERIOD_FORMAT_MESSAGE])


class DocumentModelTests(TemporaryMediaTestCase):
    def test_str_is_title(self) -> None:
        self.assertEqual(str(make_document(title="Bail fictif")), "Bail fictif")

    def test_uploader_cannot_be_deleted(self) -> None:
        user = get_user_model().objects.create_user(username="carole")
        make_document(uploaded_by=user)
        with self.assertRaises(ProtectedError), transaction.atomic():
            user.delete()


class DocumentTagTests(TemporaryMediaTestCase):
    def test_str_is_name(self) -> None:
        self.assertEqual(str(DocumentTag(name="Facture", slug="facture")), "Facture")

    def test_name_and_slug_unique(self) -> None:
        DocumentTag.objects.create(name="Facture", slug="facture")
        for fields in [
            {"name": "Facture", "slug": "facture-bis"},
            {"name": "Facture bis", "slug": "facture"},
        ]:
            with self.subTest(**fields):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    DocumentTag.objects.create(**fields)

    def test_filter_documents_by_tag(self) -> None:
        invoice = DocumentTag.objects.create(name="Facture", slug="facture")
        receipt = DocumentTag.objects.create(name="Quittance", slug="quittance")
        tagged = make_document(title="Facture électricité fictive")
        tagged.tags.set([invoice, receipt])
        make_document(title="Bail fictif")
        self.assertQuerySetEqual(Document.objects.filter(tags=invoice), [tagged])
        self.assertQuerySetEqual(receipt.documents.all(), [tagged])
