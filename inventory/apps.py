from django.apps import AppConfig


class InventoryConfig(AppConfig):
    """Multi-room stock catalog; never imports budget or projects
    (docs/ARCHITECTURE_MASTER.md sections 3 and 7)."""

    name = "inventory"
    verbose_name = "Inventaire & Stock"
