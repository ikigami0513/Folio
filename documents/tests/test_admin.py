"""Admin of the document vault, through the test client.

Uploads go to a temporary MEDIA_ROOT (TemporaryMediaTestCase), never to media/.
"""
import zipfile
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

from documents.models import Document, DocumentTag
from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload

CHANGELIST_URL = reverse("admin:documents_document_changelist")
ADD_URL = reverse("admin:documents_document_add")


class DocumentAdminTests(TemporaryMediaTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = get_user_model().objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.other_user = get_user_model().objects.create_user(username="autre")
        cls.tag = DocumentTag.objects.create(name="Quittance", slug="quittance")

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def test_pages_render(self) -> None:
        make_document()
        for url in (CHANGELIST_URL, ADD_URL, reverse("admin:documents_documenttag_add")):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_add_sets_uploaded_by_and_tags(self) -> None:
        response = self.client.post(
            ADD_URL,
            {"title": "Quittance fictive", "file": upload(), "period": "2026-12",
             "tags": [self.tag.pk], "notes": ""},
        )
        self.assertRedirects(response, CHANGELIST_URL)
        document = Document.objects.get()
        self.assertEqual(document.uploaded_by, self.admin_user)
        self.assertQuerySetEqual(document.tags.all(), [self.tag])

    def test_change_keeps_original_uploader(self) -> None:
        document = make_document(uploaded_by=self.other_user)
        response = self.client.post(
            reverse("admin:documents_document_change", args=[document.pk]),
            {"title": "Titre corrigé", "period": "", "notes": ""},
        )
        self.assertRedirects(response, CHANGELIST_URL)
        document.refresh_from_db()
        self.assertEqual(document.title, "Titre corrigé")
        self.assertEqual(document.uploaded_by, self.other_user)

    def test_add_refuses_forbidden_extension(self) -> None:
        response = self.client.post(
            ADD_URL, {"title": "Script", "file": upload("script.sh"), "period": "", "notes": ""}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("file", response.context["adminform"].form.errors)
        self.assertFalse(Document.objects.exists())

    def test_search_by_tag_name(self) -> None:
        tagged = make_document(title="Avis fictif")
        tagged.tags.set([self.tag])
        make_document(title="Plan fictif")
        response = self.client.get(CHANGELIST_URL, {"q": "quittance"})
        self.assertQuerySetEqual(response.context["cl"].result_list, [tagged])

    def test_filter_by_period(self) -> None:
        december = make_document(period="2026-12")
        make_document(period="2026-11")
        response = self.client.get(CHANGELIST_URL, {"period": "2026-12"})
        self.assertQuerySetEqual(response.context["cl"].result_list, [december])

    def test_zip_action_returns_selected_documents(self) -> None:
        selected = make_document(title="Choisi", file=upload(content=b"choisi"))
        make_document(title="Ignoré")
        with self.assertLogs("documents.services.exports", "INFO"):
            response = self.client.post(
                CHANGELIST_URL, {"action": "download_zip", "_selected_action": [selected.pk]}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertRegex(
            response["Content-Disposition"],
            r'\Aattachment; filename="documents-\d{4}-\d{2}-\d{2}\.zip"\Z',
        )
        with zipfile.ZipFile(BytesIO(b"".join(response.streaming_content))) as archive:
            self.assertEqual(archive.namelist(), ["general/choisi.pdf"])
            self.assertEqual(archive.read("general/choisi.pdf"), b"choisi")

    def test_zip_action_reports_missing_file(self) -> None:
        document = make_document()
        Path(settings.MEDIA_ROOT, document.file.name).unlink()
        with self.assertLogs("documents.admin", "WARNING"):
            response = self.client.post(
                CHANGELIST_URL,
                {"action": "download_zip", "_selected_action": [document.pk]},
                follow=True,
            )
        self.assertContains(
            response, "Fichier introuvable sur le disque pour le document « Quittance fictive »."
        )


class DocumentTagAdminTests(TemporaryMediaTestCase):
    def test_slug_prepopulated_from_name(self) -> None:
        admin_user = get_user_model().objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        self.client.force_login(admin_user)
        response = self.client.get(reverse("admin:documents_documenttag_add"))
        prepopulated = response.context["adminform"].prepopulated_fields
        self.assertEqual(
            [(item["field"].name, [dep.name for dep in item["dependencies"]])
             for item in prepopulated],
            [("slug", ["name"])],
        )
