"""Base test case that keeps uploads out of the real media/ folder."""
import tempfile

from django.test import TestCase, override_settings


class TemporaryMediaTestCase(TestCase):
    """TestCase whose MEDIA_ROOT is a temporary folder, removed after the class.

    Uploaded files are written to disk and are not rolled back with the database
    transaction: without this, every run would leave fictitious files in media/.
    Class contexts are exited in reverse order: settings restored, then folder removed.
    """

    @classmethod
    def setUpClass(cls) -> None:
        media_root = cls.enterClassContext(
            tempfile.TemporaryDirectory(prefix="folio-test-media-")
        )
        cls.enterClassContext(override_settings(MEDIA_ROOT=media_root))
        super().setUpClass()
