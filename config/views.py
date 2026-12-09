"""Project-level views that belong to no app.

``serve_protected_media`` replaces public media serving: every file under
``MEDIA_ROOT`` (household documents, later inventory files) is private and is only
sent to someone signed in to the admin.
"""
import logging
from pathlib import Path

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404, HttpRequest
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)


@require_safe
def serve_protected_media(request: HttpRequest, path: str) -> FileResponse:
    """Send one file of ``MEDIA_ROOT``; access is checked by ``admin_view`` in the URLconf.

    ``default_storage.path()`` refuses any path that leaves ``MEDIA_ROOT`` (``../``,
    absolute path): such a request gets the same 404 as a missing file, so the
    answer never tells whether a file exists outside the folder. The response is
    ``inline``: the browser shows a PDF or an image and downloads what it cannot
    display.
    """
    try:
        full_path = Path(default_storage.path(path))
    except SuspiciousFileOperation:
        logger.warning("Media path outside MEDIA_ROOT refused: %s", path)
        raise Http404 from None
    if not full_path.is_file():
        raise Http404
    return FileResponse(full_path.open("rb"))
