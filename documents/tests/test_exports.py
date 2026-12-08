"""Service build_documents_zip: folders, cleaned names, collisions, contents.

Uploads go to a temporary MEDIA_ROOT (TemporaryMediaTestCase), never to media/.
"""
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import QuerySet

from common.validators import PERIOD_FORMAT_MESSAGE
from documents.models import Document
from documents.services.exports import build_documents_zip
from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload

LOGGER_NAME = "documents.services.exports"


class BuildDocumentsZipTests(TemporaryMediaTestCase):
    def export(self, documents: QuerySet[Document] | None = None) -> dict[str, bytes]:
        """Build the archive and return {entry name: content}, after checking its CRCs."""
        if documents is None:
            documents = Document.objects.all()
        with self.assertLogs(LOGGER_NAME, "INFO"):
            buffer = build_documents_zip(documents)
        with zipfile.ZipFile(buffer) as archive:
            self.assertIsNone(archive.testzip())
            return {name: archive.read(name) for name in archive.namelist()}

    def test_folders_names_and_contents(self) -> None:
        make_document(
            title="Quittance loyer décembre",
            period="2026-12",
            file=upload("quittance.PDF", b"quittance"),
        )
        make_document(title="Plan de la cave", file=upload("plan.png", b"plan"))
        self.assertEqual(
            self.export(),
            {
                "2026-12/quittance-loyer-decembre.pdf": b"quittance",
                "general/plan-de-la-cave.png": b"plan",
            },
        )

    def test_collisions_suffixed_in_upload_order(self) -> None:
        for content in (b"1", b"2", b"3"):
            make_document(title="Facture", period="2026-12", file=upload(content=content))
        self.assertEqual(
            self.export(),
            {
                "2026-12/facture.pdf": b"1",
                "2026-12/facture_2.pdf": b"2",
                "2026-12/facture_3.pdf": b"3",
            },
        )

    def test_same_title_in_another_folder_not_suffixed(self) -> None:
        make_document(title="Facture", period="2026-12", file=upload(content=b"1"))
        make_document(title="Facture", file=upload(content=b"2"))
        self.assertEqual(
            self.export(), {"2026-12/facture.pdf": b"1", "general/facture.pdf": b"2"}
        )

    def test_title_already_ending_like_a_suffix(self) -> None:
        for title, content in (("Facture", b"1"), ("Facture_2", b"2"), ("Facture", b"3")):
            make_document(title=title, file=upload(content=content))
        self.assertEqual(
            self.export(),
            {
                "general/facture.pdf": b"1",
                "general/facture_2.pdf": b"2",
                "general/facture_3.pdf": b"3",
            },
        )

    def test_fallback_name_and_no_path_traversal(self) -> None:
        make_document(title="../../etc", file=upload(content=b"1"))
        make_document(title="???", file=upload(content=b"2"))
        self.assertEqual(
            self.export(), {"general/etc.pdf": b"1", "general/document.pdf": b"2"}
        )

    def test_only_given_documents_exported(self) -> None:
        kept = make_document(title="Gardé", file=upload(content=b"1"))
        make_document(title="Exclu", file=upload(content=b"2"))
        self.assertEqual(
            self.export(Document.objects.filter(pk=kept.pk)), {"general/garde.pdf": b"1"}
        )

    def test_empty_queryset_gives_empty_archive(self) -> None:
        self.assertEqual(self.export(Document.objects.none()), {})

    def test_missing_file_refused(self) -> None:
        document = make_document()
        Path(settings.MEDIA_ROOT, document.file.name).unlink()
        with self.assertRaises(ValidationError) as caught:
            build_documents_zip(Document.objects.all())
        self.assertEqual(
            caught.exception.messages,
            ["Fichier introuvable sur le disque pour le document « Quittance fictive »."],
        )

    def test_unchecked_stored_period_refused(self) -> None:
        document = make_document()
        Document.objects.filter(pk=document.pk).update(period="../x")
        with self.assertRaises(ValidationError) as caught:
            build_documents_zip(Document.objects.all())
        self.assertEqual(caught.exception.messages, [PERIOD_FORMAT_MESSAGE])
