"""Project supplies: creation, line prices and totals against the project budget.

No access control here, as in ``projects.py``: the admin checks rights (ticket
017) before calling. Errors are ``ValidationError`` with French messages.
Amounts are ``Decimal`` rounded to the cent in ``ROUND_HALF_UP``; sums are done
in Python on columns, never by ``Sum``, which SQLite returns unquantized.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.db import transaction

from projects.models import Project, SupplyItem, SupplyStatus

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def create_supply(**fields: Any) -> SupplyItem:
    """Create a supply, completing ``project`` and ``name`` when they are omitted.

    The only creation path (as ``create_item`` in ``inventory``): the model fills
    nothing itself, because ``full_clean()`` and the admin form refuse an empty
    required field before any ``clean()`` could complete it. ``project`` comes
    from ``task`` when absent or ``None``; ``name`` from ``inventory_item.name``
    when absent or empty (the admin form sends ``""``). A given value is never
    replaced: a project that contradicts the task is refused by ``clean()``.
    """
    with transaction.atomic():
        task = fields.get("task")
        if fields.get("project") is None and task is not None:
            fields["project"] = task.project
        inventory_item = fields.get("inventory_item")
        if not fields.get("name") and inventory_item is not None:
            fields["name"] = inventory_item.name
        supply = SupplyItem(**fields)
        supply.full_clean()
        supply.save()
    return supply


def effective_unit_price(supply: SupplyItem) -> Decimal:
    """Actual unit price, else estimated, else ``0.00`` (nothing typed yet)."""
    if supply.actual_unit_price is not None:
        return supply.actual_unit_price
    if supply.estimated_unit_price is not None:
        return supply.estimated_unit_price
    return ZERO


def line_total(supply: SupplyItem) -> Decimal:
    """Price of the line, rounded to the cent (``0.00`` without any price)."""
    return (supply.quantity * effective_unit_price(supply)).quantize(
        CENT, rounding=ROUND_HALF_UP
    )


@dataclass(frozen=True)
class SupplyTotals:
    """Supply totals of a project by status, compared with its budget.

    ``budget_remaining`` is negative when the budget is exceeded (it says by how
    much); it and ``is_over_budget`` are ``None`` for a project without budget.
    """

    total_to_buy: Decimal
    total_ordered: Decimal
    total_acquired: Decimal
    grand_total: Decimal
    budget_limit: Decimal | None

    @property
    def budget_remaining(self) -> Decimal | None:
        if self.budget_limit is None:
            return None
        return self.budget_limit - self.grand_total

    @property
    def is_over_budget(self) -> bool | None:
        """Strict: spending exactly the budget is not an overrun."""
        if self.budget_limit is None:
            return None
        return self.grand_total > self.budget_limit


def project_supply_totals(project: Project) -> SupplyTotals:
    """Sum the line totals of a project's supplies, in one query.

    ``total_acquired`` gathers ``RECEIVED`` and ``TAKEN_FROM_STOCK``;
    ``grand_total`` is the sum of the three totals, hence of every line.
    """
    totals = {status: ZERO for status in SupplyStatus}
    for supply in SupplyItem.objects.filter(project=project):
        totals[supply.status] += line_total(supply)
    total_to_buy = totals[SupplyStatus.TO_BUY]
    total_ordered = totals[SupplyStatus.ORDERED]
    total_acquired = totals[SupplyStatus.RECEIVED] + totals[SupplyStatus.TAKEN_FROM_STOCK]
    return SupplyTotals(
        total_to_buy=total_to_buy,
        total_ordered=total_ordered,
        total_acquired=total_acquired,
        grand_total=total_to_buy + total_ordered + total_acquired,
        budget_limit=project.budget_limit,
    )
