"""Read-only searches in the stock, shared by the dashboard and ``projects``."""
from django.db.models import F, Q, QuerySet

from inventory.models import InventoryItem


def search_inventory(
    query: str = "",
    inventory_slug: str = "",
    category_slug: str = "",
    bin_prefix: str = "",
    condition: str = "",
    in_stock_only: bool = False,
    low_stock_only: bool = False,
) -> QuerySet[InventoryItem]:
    """Return the active items of the active inventories matching every filter.

    An empty argument does not filter; an unknown slug or condition simply
    matches nothing, so a value taken from a URL needs no check beforehand. An
    inactive category hides nothing: its items are still on the shelves.

    ``query`` is looked up in the name, reference, bin code and specs. Under
    SQLite, case is only ignored for unaccented letters: ``écrou`` does not find
    ``Écrou``.

    ``bin_prefix`` matches whole segments: ``A-4`` finds ``A-4`` and ``A-4-2``,
    not ``A-40-1``, which is another bin. It does not go through
    ``normalize_bin_code()``, which refuses a single segment such as ``A``.
    """
    items = InventoryItem.objects.filter(is_active=True, inventory__is_active=True)

    text = query.strip()
    if text:
        items = items.filter(
            Q(name__icontains=text)
            | Q(reference__icontains=text)
            | Q(bin_code__icontains=text)
            | Q(specs__icontains=text)
        )
    if inventory_slug:
        items = items.filter(inventory__slug=inventory_slug)
    if category_slug:
        items = items.filter(category__slug=category_slug)
    prefix = bin_prefix.strip().rstrip("-")
    if prefix:
        items = items.filter(Q(bin_code__iexact=prefix) | Q(bin_code__istartswith=f"{prefix}-"))
    if condition:
        items = items.filter(condition=condition)
    if in_stock_only:
        items = items.filter(quantity__gt=0)
    if low_stock_only:
        # Same rule as InventoryItem.is_low_stock, which SQL cannot call.
        items = items.filter(min_stock_alert__gt=0, quantity__lte=F("min_stock_alert"))

    # "pk" settles the order of items sharing a name.
    return items.select_related("inventory", "category").order_by("name", "pk")
