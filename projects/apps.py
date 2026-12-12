from django.apps import AppConfig


class ProjectsConfig(AppConfig):
    """Collaborative project tracking; may import documents and inventory, never
    budget (docs/ARCHITECTURE_MASTER.md sections 3 and 8)."""

    name = "projects"
    verbose_name = "Projets & Chantiers"
