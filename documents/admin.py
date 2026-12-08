"""Unfold admin of the document vault (docs/ARCHITECTURE_MASTER.md section 5.3).

The admin does not call ``create_document``: its ModelForm already runs
``full_clean()``, and Django saves the row then its tags in its own
transaction. The service exists for the other apps.
"""
import logging

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.forms import ModelForm
from django.http import FileResponse, HttpRequest
from django.utils import timezone
from unfold.admin import ModelAdmin

from documents.models import Document, DocumentTag
from documents.services.exports import build_documents_zip

logger = logging.getLogger(__name__)


@admin.register(DocumentTag)
class DocumentTagAdmin(ModelAdmin):
    """Free tags; the slug is filled in from the name while typing."""

    list_display = ["name", "slug"]
    search_fields = ["name"]  # required by DocumentAdmin.autocomplete_fields
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Document)
class DocumentAdmin(ModelAdmin):
    """Full CRUD of the vault, with a ZIP export of the selected documents."""

    list_display = ["title", "period", "uploaded_by", "uploaded_at"]
    list_filter = ["tags", "period", "uploaded_by"]
    list_select_related = ["uploaded_by"]
    search_fields = ["title", "notes", "tags__name"]
    autocomplete_fields = ["tags"]
    fields = ["title", "file", "period", "tags", "notes", "uploaded_by", "uploaded_at"]
    readonly_fields = ["uploaded_by", "uploaded_at"]
    actions = ["download_zip"]

    def save_model(
        self, request: HttpRequest, obj: Document, form: ModelForm, change: bool
    ) -> None:
        """Record the logged-in user as uploader, at creation only."""
        if not change:
            obj.uploaded_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Télécharger l'archive ZIP", permissions=["view"])
    def download_zip(
        self, request: HttpRequest, queryset: QuerySet[Document]
    ) -> FileResponse | None:
        """Send the selected documents as one ZIP; a service error becomes a message."""
        try:
            archive = build_documents_zip(queryset)
        except ValidationError as error:
            logger.warning("ZIP export refused: %s", error.messages)
            self.message_user(request, " ".join(error.messages), messages.ERROR)
            return None
        filename = f"documents-{timezone.localdate():%Y-%m-%d}.zip"
        return FileResponse(archive, as_attachment=True, filename=filename)
