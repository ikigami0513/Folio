"""Uploaded files are served only to users signed in to the admin (ROADMAP section 15)."""
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import FileResponse

from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload

PDF_CONTENT = b"%PDF-1.4 contenu fictif"


class ProtectedMediaTests(TemporaryMediaTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        user_model = get_user_model()
        cls.staff_user = user_model.objects.create_user(username="membre", is_staff=True)
        cls.plain_user = user_model.objects.create_user(username="visiteur")
        cls.document = make_document(file=upload("releve.pdf", PDF_CONTENT))
        cls.url = cls.document.file.url

    def test_staff_user_gets_the_file_inline(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response, FileResponse)
        self.assertEqual(b"".join(response.streaming_content), PDF_CONTENT)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response["Content-Disposition"].startswith("inline"))
        self.assertIn("private", response["Cache-Control"])

    def test_anonymous_user_is_sent_to_login_then_back(self) -> None:
        response = self.client.get(self.url)
        self.assertRedirects(
            response, f"/admin/login/?next={self.url}", fetch_redirect_response=False
        )

    def test_signed_in_user_without_admin_access_is_refused(self) -> None:
        self.client.force_login(self.plain_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/admin/login/"))

    def test_missing_file_is_404(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.get(f"{settings.MEDIA_URL}documents/general/absent.pdf")
        self.assertEqual(response.status_code, 404)

    def test_directory_is_404(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.get(f"{settings.MEDIA_URL}documents/general/")
        self.assertEqual(response.status_code, 404)

    def test_relative_path_out_of_media_root_is_404(self) -> None:
        # A real file of the project, reached from MEDIA_ROOT through "../".
        target = os.path.relpath(Path(settings.BASE_DIR) / "manage.py", settings.MEDIA_ROOT)
        self.client.force_login(self.staff_user)
        with self.assertLogs("config.views", level="WARNING"):
            response = self.client.get(f"{settings.MEDIA_URL}{target}")
        self.assertEqual(response.status_code, 404)

    def test_absolute_path_is_404(self) -> None:
        self.client.force_login(self.staff_user)
        with self.assertLogs("config.views", level="WARNING"):
            response = self.client.get(f"{settings.MEDIA_URL}/etc/hostname")
        self.assertEqual(response.status_code, 404)

    def test_post_is_refused(self) -> None:
        self.client.force_login(self.staff_user)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 405)
