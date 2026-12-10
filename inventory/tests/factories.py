"""Factories of fictitious data for the inventory tests (never real data)."""
from inventory.models import Inventory, InventoryItem, ItemCategory


def make_inventory(name: str = "Atelier", slug: str = "atelier") -> Inventory:
    """Return the fictitious inventory with this slug, created on first use."""
    return Inventory.objects.get_or_create(slug=slug, defaults={"name": name})[0]


def make_category(name: str = "Visserie", slug: str = "visserie") -> ItemCategory:
    """Return the fictitious category with this slug, created on first use."""
    return ItemCategory.objects.get_or_create(slug=slug, defaults={"name": name})[0]


def make_item(**overrides: object) -> InventoryItem:
    """Insert a fictitious item, in the shared inventory and category by default."""
    fields: dict[str, object] = {"name": "Vis M3x10 fictive", "bin_code": "A-4-2"}
    fields.update(overrides)
    if "inventory" not in fields:
        fields["inventory"] = make_inventory()
    if "category" not in fields:
        fields["category"] = make_category()
    return InventoryItem.objects.create(**fields)
