"""Stock changes: the only code that writes a quantity or a ``StockMovement``.

Also the public entry point for ``projects`` (docs/ARCHITECTURE_MASTER.md
section 3.2). Errors are ``ValidationError`` with a French message.
"""
from decimal import Decimal
from typing import Any

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.formats import localize

from inventory.models import (
    QUANTITY_NEGATIVE_MESSAGE,
    InventoryItem,
    MovementReason,
    StockMovement,
)

ITEM_NOT_FOUND_MESSAGE = "Cet article n'existe pas ou plus."
STOCK_UNCHANGED_MESSAGE = "La quantité comptée est déjà celle du stock."
INSUFFICIENT_STOCK_MESSAGE = (
    "Stock insuffisant pour « %(item)s » : %(requested)s à retirer, "
    "%(available)s en stock (unité : %(unit)s)."
)


class InsufficientStockError(ValidationError):
    """More units were requested than the item holds."""


def adjust_stock(
    item_id: int,
    delta: Decimal,
    reason: str,
    performed_by: AbstractUser | None = None,
    reference_note: str = "",
) -> StockMovement:
    """Add ``delta`` to the quantity of an item and return the recorded movement.

    Takes an identifier rather than an instance: the quantity is always read
    back inside the transaction, so a stale object cannot corrupt the stock.
    ``select_for_update()`` does nothing under SQLite, where ``atomic()`` already
    takes the write lock (``transaction_mode = "IMMEDIATE"``).

    Raises ``InsufficientStockError`` if the stock would become negative, and
    ``ValidationError`` for any other invalid input; nothing is written then.
    """
    with transaction.atomic():
        try:
            item = InventoryItem.objects.select_for_update().get(pk=item_id)
        except InventoryItem.DoesNotExist as error:
            raise ValidationError(ITEM_NOT_FOUND_MESSAGE) from error

        movement = StockMovement(
            item=item,
            delta=delta,
            quantity_after=item.quantity,
            reason=reason,
            performed_by=performed_by,
            reference_note=reference_note,
        )
        # Before any arithmetic: NaN or too many digits must be a clean refusal.
        movement.clean_fields()

        item.quantity += movement.delta
        if item.quantity < 0:
            raise InsufficientStockError(
                INSUFFICIENT_STOCK_MESSAGE,
                params={
                    "item": item.name,
                    "requested": localize(-movement.delta),
                    "available": localize(movement.quantity_after),
                    "unit": item.unit,
                },
            )
        movement.quantity_after = item.quantity
        # Again, in full: checks the resulting quantity and the zero delta.
        movement.full_clean()

        # auto_now only writes "updated_at" if it is listed here.
        item.save(update_fields=["quantity", "updated_at"])
        movement.save()
    return movement


def set_stock(
    item_id: int,
    quantity: Decimal,
    performed_by: AbstractUser | None = None,
    reference_note: str = "",
) -> StockMovement:
    """Bring the stock of an item to a counted quantity, as an ``ADJUSTMENT``.

    The difference is computed here, on the quantity read inside the
    transaction: the one a page displayed may be stale by the time it is sent.

    Raises ``ValidationError`` for an unknown item, an invalid quantity, or one
    the stock already holds (nothing to record); nothing is written then.
    """
    # Before any arithmetic or comparison, which a NaN would crash.
    quantity = InventoryItem._meta.get_field("quantity").clean(quantity, None)
    if quantity < 0:
        raise ValidationError(QUANTITY_NEGATIVE_MESSAGE)
    with transaction.atomic():
        try:
            item = InventoryItem.objects.select_for_update().get(pk=item_id)
        except InventoryItem.DoesNotExist as error:
            raise ValidationError(ITEM_NOT_FOUND_MESSAGE) from error
        delta = quantity - item.quantity
        if delta == 0:
            raise ValidationError(STOCK_UNCHANGED_MESSAGE)
        return adjust_stock(
            item_id,
            delta,
            MovementReason.ADJUSTMENT,
            performed_by=performed_by,
            reference_note=reference_note,
        )


def create_item(
    *,
    quantity: Decimal = Decimal("0.00"),
    performed_by: AbstractUser | None = None,
    **fields: Any,
) -> InventoryItem:
    """Create an item and record its opening stock as an ``INITIAL`` movement.

    The item is inserted empty, then filled by ``adjust_stock()``, so that its
    movements always add up to its quantity. An explicit service rather than a
    ``post_save`` signal, which would also fire for every test factory.
    """
    with transaction.atomic():
        item = InventoryItem(quantity=quantity, **fields)
        # Validates the requested quantity too, hence before resetting it.
        item.full_clean()
        initial_quantity = item.quantity
        item.quantity = Decimal("0.00")
        item.save()
        if initial_quantity > 0:
            adjust_stock(
                item.pk, initial_quantity, MovementReason.INITIAL, performed_by=performed_by
            )
            item.refresh_from_db(fields=["quantity", "updated_at"])
    return item
