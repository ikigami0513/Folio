from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    """Shared document vault; knows no business app (docs/ARCHITECTURE_MASTER.md section 5)."""

    name = "documents"
    verbose_name = "Coffre documentaire"
