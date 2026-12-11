"""Inventory part of the admin dashboard (docs/ARCHITECTURE_MASTER.md section 7.3).

``get_inventory_dashboard_context(request)`` gathers every figure of the
Inventory section for the inventory asked in the URL (``?inventory=all|<slug>``).
The items counted are always those of ``search_inventory()`` (active items of the
active inventories): no stock rule is restated here and nothing is written.
``config/dashboard.py`` will assemble it with the other apps' parts (ticket 007).

The number of queries is fixed, whatever the number of inventories, items or
movements: counts are grouped by inventory in SQL, and the recent movements are
read with their item, inventory and author.
"""
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from inventory.models import Inventory, InventoryItem, ItemCondition, StockMovement
from inventory.services.queries import search_inventory

logger = logging.getLogger(__name__)

ALL_INVENTORIES = "all"
RECENT_MOVEMENTS_LIMIT = 15
MOVEMENTS_WINDOW = timedelta(days=7)


def dashboard_inventory(
    raw: str | None, inventories: tuple[Inventory, ...]
) -> tuple[Inventory | None, bool]:
    """Return the inventory to show (``None`` = all), and whether the requested one was refused.

    Missing, empty or ``all``: every active inventory. An unknown or inactive
    slug: every active inventory too, flagged so the page can say so. The
    dashboard is the admin's home page: it must always open.
    """
    if not raw or raw == ALL_INVENTORIES:
        return None, False
    for inventory in inventories:
        if inventory.slug == raw:
            return inventory, False
    logger.info("Dashboard inventory %r refused, all inventories shown", raw)
    return None, True


@dataclass(frozen=True)
class InventoryRow:
    """One line of the breakdown by inventory."""

    inventory: Inventory
    item_count: int
    in_stock_count: int
    low_stock_count: int


@dataclass(frozen=True)
class InventoryDashboard:
    """Everything the Inventory section of the dashboard shows.

    Only what the queries returned is stored; the KPI totals are derived from
    the breakdown, so they can never disagree with it.
    """

    inventories: tuple[Inventory, ...]
    selected_inventory: Inventory | None
    invalid_inventory: bool
    rows: tuple[InventoryRow, ...]
    salvaged_count: int
    low_stock_items: tuple[InventoryItem, ...]
    can_view_movements: bool
    movements_last_7_days: int | None
    recent_movements: tuple[StockMovement, ...]

    @property
    def selected_slug(self) -> str:
        """Value of ``?inventory=`` for the current choice, for the selector."""
        return self.selected_inventory.slug if self.selected_inventory else ALL_INVENTORIES

    @property
    def in_stock_count(self) -> int:
        """Item references with a quantity above zero."""
        return sum(row.in_stock_count for row in self.rows)

    @property
    def low_stock_count(self) -> int:
        """Items at or under their alert threshold."""
        return sum(row.low_stock_count for row in self.rows)


def _can(request: HttpRequest, model: str) -> bool:
    """Same rule as the sidebar entries: view or change permission."""
    user = request.user
    return user.has_perm(f"inventory.view_{model}") or user.has_perm(
        f"inventory.change_{model}"
    )


def _count_by_inventory(items: QuerySet[InventoryItem]) -> dict[int, int]:
    """Count the items of ``items`` per inventory, in a single grouped query.

    ``order_by()`` drops the ordering of ``search_inventory()``, which would
    otherwise be added to the ``GROUP BY`` and split the counts.
    """
    return dict(
        items.order_by()
        .values("inventory_id")
        .annotate(count=Count("pk"))
        .values_list("inventory_id", "count")
    )


def _movements(selected: Inventory | None) -> QuerySet[StockMovement]:
    """Movements of the active inventories (or of the selected one).

    A deactivated item keeps its movements: the history stays true. Those of an
    inactive inventory are left out, like its items.
    """
    movements = StockMovement.objects.filter(item__inventory__is_active=True)
    if selected is not None:
        movements = movements.filter(item__inventory=selected)
    return movements


def get_inventory_dashboard_context(request: HttpRequest) -> dict[str, Any]:
    """Return ``{"inventory_dashboard": InventoryDashboard}``, or ``{}`` if the user may not see it.

    The figures are shown to users who may open the items; the movements only
    to those who may open the stock history, and are not even queried otherwise.
    """
    if not _can(request, "inventoryitem"):
        return {}
    inventories = tuple(Inventory.objects.filter(is_active=True).order_by("name", "pk"))
    selected, invalid = dashboard_inventory(request.GET.get("inventory"), inventories)
    slug = selected.slug if selected else ""

    totals = _count_by_inventory(search_inventory(inventory_slug=slug))
    in_stock = _count_by_inventory(search_inventory(inventory_slug=slug, in_stock_only=True))
    low_stock_items = tuple(search_inventory(inventory_slug=slug, low_stock_only=True))
    low_stock: dict[int, int] = {}
    for item in low_stock_items:
        low_stock[item.inventory_id] = low_stock.get(item.inventory_id, 0) + 1
    rows = tuple(
        InventoryRow(
            inventory=inventory,
            item_count=totals.get(inventory.pk, 0),
            in_stock_count=in_stock.get(inventory.pk, 0),
            low_stock_count=low_stock.get(inventory.pk, 0),
        )
        for inventory in ((selected,) if selected else inventories)
    )
    salvaged_count = search_inventory(
        inventory_slug=slug, condition=ItemCondition.SALVAGED
    ).count()

    can_view_movements = _can(request, "stockmovement")
    movements_last_7_days: int | None = None
    recent_movements: tuple[StockMovement, ...] = ()
    if can_view_movements:
        movements = _movements(selected)
        movements_last_7_days = movements.filter(
            created_at__gte=timezone.now() - MOVEMENTS_WINDOW
        ).count()
        recent_movements = tuple(
            movements.select_related("item__inventory", "performed_by").order_by(
                "-created_at", "-id"
            )[:RECENT_MOVEMENTS_LIMIT]
        )

    return {
        "inventory_dashboard": InventoryDashboard(
            inventories=inventories,
            selected_inventory=selected,
            invalid_inventory=invalid,
            rows=rows,
            salvaged_count=salvaged_count,
            low_stock_items=low_stock_items,
            can_view_movements=can_view_movements,
            movements_last_7_days=movements_last_7_days,
            recent_movements=recent_movements,
        )
    }
