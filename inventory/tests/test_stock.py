"""Stock movements: every quantity change is checked, atomic and recorded."""
import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from inventory.models import (
    DELTA_ZERO_MESSAGE,
    QUANTITY_NEGATIVE_MESSAGE,
    InventoryItem,
    MovementReason,
    StockMovement,
)
from inventory.services.stock import (
    ITEM_NOT_FOUND_MESSAGE,
    STOCK_UNCHANGED_MESSAGE,
    InsufficientStockError,
    adjust_stock,
    create_item,
    set_stock,
)
from inventory.tests.factories import make_category, make_inventory, make_item


class StockAssertions(TestCase):
    """Shared helpers; holds no test of its own."""

    def assertQuantity(self, item: InventoryItem, expected: str) -> None:
        """Compare the stored quantity as text, so that cents are checked too."""
        stored = InventoryItem.objects.get(pk=item.pk).quantity
        self.assertEqual(str(stored), expected)


class AdjustStockTests(StockAssertions):
    def test_entry_and_exit(self) -> None:
        item = make_item(quantity=Decimal("5.00"))
        user = get_user_model().objects.create_user("alice-fictive")

        adjust_stock(item.pk, Decimal("2.50"), MovementReason.RESTOCK)
        self.assertQuantity(item, "7.50")
        movement = adjust_stock(
            item.pk,
            Decimal("-3"),
            MovementReason.CONSUMED,
            performed_by=user,
            reference_note="Essai fictif",
        )
        self.assertQuantity(item, "4.50")

        movement.refresh_from_db()
        self.assertEqual(movement.item, item)
        self.assertEqual(str(movement.delta), "-3.00")
        self.assertEqual(str(movement.quantity_after), "4.50")
        self.assertEqual(movement.reason, MovementReason.CONSUMED)
        self.assertEqual(movement.performed_by, user)
        self.assertEqual(movement.reference_note, "Essai fictif")
        self.assertEqual(
            [str(m.quantity_after) for m in item.movements.all()], ["4.50", "7.50"]
        )

    def test_whole_stock_can_be_taken(self) -> None:
        item = make_item(quantity=Decimal("5.00"))
        movement = adjust_stock(item.pk, Decimal("-5.00"), MovementReason.CONSUMED)
        self.assertEqual(str(movement.quantity_after), "0.00")
        self.assertQuantity(item, "0.00")

    def test_updated_at_moves_forward(self) -> None:
        item = make_item()
        past = timezone.now() - datetime.timedelta(days=1)
        InventoryItem.objects.filter(pk=item.pk).update(updated_at=past)
        adjust_stock(item.pk, Decimal("1.00"), MovementReason.RESTOCK)
        item.refresh_from_db()
        self.assertGreater(item.updated_at, past)

    def test_only_the_quantity_is_written_on_the_item(self) -> None:
        # adjust_stock() never sees the caller's unsaved edits.
        item = make_item()
        item.name = "Nom non enregistré"
        adjust_stock(item.pk, Decimal("1.00"), MovementReason.RESTOCK)
        item.refresh_from_db()
        self.assertEqual(item.name, "Vis M3x10 fictive")

    def test_stale_instance_does_not_skew_the_stock(self) -> None:
        item = make_item(quantity=Decimal("10.00"))
        adjust_stock(item.pk, Decimal("-4.00"), MovementReason.CONSUMED)
        self.assertEqual(item.quantity, Decimal("10.00"))
        movement = adjust_stock(item.pk, Decimal("-4.00"), MovementReason.CONSUMED)
        self.assertEqual(str(movement.quantity_after), "2.00")
        self.assertQuantity(item, "2.00")

    def test_insufficient_stock(self) -> None:
        item = make_item(quantity=Decimal("5.00"))
        with self.assertRaises(InsufficientStockError) as caught:
            adjust_stock(item.pk, Decimal("-5.01"), MovementReason.CONSUMED)
        self.assertEqual(
            caught.exception.messages,
            [
                "Stock insuffisant pour « Vis M3x10 fictive » : 5,01 à retirer, "
                "5,00 en stock (unité : pièce)."
            ],
        )
        self.assertIsInstance(caught.exception, ValidationError)
        self.assertQuantity(item, "5.00")
        self.assertFalse(StockMovement.objects.exists())

    def test_invalid_input_writes_nothing(self) -> None:
        item = make_item(quantity=Decimal("5.00"))
        for delta, reason in [
            ("0.00", MovementReason.ADJUSTMENT),
            ("1.001", MovementReason.ADJUSTMENT),
            ("123456789.00", MovementReason.ADJUSTMENT),
            # Valid by itself, but the resulting quantity exceeds max_digits.
            ("99999999.99", MovementReason.ADJUSTMENT),
            ("NaN", MovementReason.ADJUSTMENT),
            ("1.00", "UNKNOWN"),
            ("1.00", ""),
        ]:
            with self.subTest(delta=delta, reason=reason):
                with self.assertRaises(ValidationError):
                    adjust_stock(item.pk, Decimal(delta), reason)
                self.assertQuantity(item, "5.00")
                self.assertFalse(StockMovement.objects.exists())

    def test_zero_delta_explained_in_french(self) -> None:
        item = make_item()
        with self.assertRaises(ValidationError) as caught:
            adjust_stock(item.pk, Decimal("0.00"), MovementReason.ADJUSTMENT)
        self.assertEqual(caught.exception.messages, [DELTA_ZERO_MESSAGE])

    def test_unknown_item(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            adjust_stock(0, Decimal("1.00"), MovementReason.RESTOCK)
        self.assertEqual(caught.exception.messages, [ITEM_NOT_FOUND_MESSAGE])


class SetStockTests(StockAssertions):
    def test_count_records_the_exact_difference(self) -> None:
        user = get_user_model().objects.create_user("alice-fictive")
        for counted, delta in [("7.25", "2.25"), ("2.00", "-5.25"), ("0.00", "-2.00")]:
            with self.subTest(counted=counted):
                item = InventoryItem.objects.first() or make_item(quantity=Decimal("5.00"))
                movement = set_stock(
                    item.pk, Decimal(counted), performed_by=user, reference_note="Comptage fictif"
                )
                movement.refresh_from_db()
                self.assertQuantity(item, counted)
                self.assertEqual(str(movement.delta), delta)
                self.assertEqual(str(movement.quantity_after), counted)
                self.assertEqual(movement.reason, MovementReason.ADJUSTMENT)
                self.assertEqual(movement.performed_by, user)
                self.assertEqual(movement.reference_note, "Comptage fictif")
        self.assertEqual(StockMovement.objects.count(), 3)

    def test_item_changed_meanwhile_does_not_skew_the_result(self) -> None:
        item = make_item(quantity=Decimal("10.00"))
        adjust_stock(item.pk, Decimal("-4.00"), MovementReason.CONSUMED)
        self.assertEqual(item.quantity, Decimal("10.00"))  # stale
        movement = set_stock(item.pk, Decimal("8.00"))
        self.assertEqual(str(movement.delta), "2.00")
        self.assertQuantity(item, "8.00")

    def test_refusals_write_nothing(self) -> None:
        item = make_item(quantity=Decimal("5.00"))
        for quantity, message in [
            ("5.00", STOCK_UNCHANGED_MESSAGE),
            ("5", STOCK_UNCHANGED_MESSAGE),
            ("-1.00", QUANTITY_NEGATIVE_MESSAGE),
            ("1.001", None),
            ("123456789.00", None),
            ("NaN", None),
            ("sNaN", None),
            ("Infinity", None),
        ]:
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError) as caught:
                    set_stock(item.pk, Decimal(quantity))
                if message:
                    self.assertEqual(caught.exception.messages, [message])
                self.assertQuantity(item, "5.00")
                self.assertFalse(StockMovement.objects.exists())

    def test_unknown_item(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            set_stock(0, Decimal("1.00"))
        self.assertEqual(caught.exception.messages, [ITEM_NOT_FOUND_MESSAGE])


class StockMovementModelTests(TestCase):
    def make_movement(self, **overrides: object) -> StockMovement:
        fields: dict[str, object] = {
            "delta": Decimal("1.00"),
            "quantity_after": Decimal("1.00"),
            "reason": MovementReason.RESTOCK,
        }
        fields.update(overrides)
        if "item" not in fields:
            fields["item"] = make_item()
        return StockMovement.objects.create(**fields)

    def test_zero_delta_refused_by_database(self) -> None:
        item = make_item()
        for delta in ["0", "0.00"]:
            with self.subTest(delta=delta):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.make_movement(item=item, delta=Decimal(delta))

    def test_str(self) -> None:
        movement = self.make_movement(delta=Decimal("2.00"))
        self.assertEqual(str(movement), "Vis M3x10 fictive : +2.00")

    def test_newest_first(self) -> None:
        item = make_item()
        movements = [self.make_movement(item=item) for _ in range(3)]
        now = timezone.now()
        # The first row is made the latest; the two others share one instant.
        StockMovement.objects.update(created_at=now)
        StockMovement.objects.filter(pk=movements[0].pk).update(
            created_at=now + datetime.timedelta(hours=1)
        )
        self.assertQuerySetEqual(
            StockMovement.objects.all(), [movements[0], movements[2], movements[1]]
        )

    def test_deleting_the_user_keeps_the_movement(self) -> None:
        user = get_user_model().objects.create_user("alice-fictive")
        movement = self.make_movement(performed_by=user)
        user.delete()
        movement.refresh_from_db()
        self.assertIsNone(movement.performed_by)

    def test_item_with_movements_cannot_be_deleted(self) -> None:
        item = make_item()
        self.make_movement(item=item)
        with self.assertRaises(ProtectedError), transaction.atomic():
            item.delete()

    def test_item_without_movement_can_be_deleted(self) -> None:
        make_item().delete()
        self.assertFalse(InventoryItem.objects.exists())

    def test_item_is_active_by_default(self) -> None:
        item = make_item()
        item.refresh_from_db()
        self.assertIs(item.is_active, True)


class CreateItemTests(StockAssertions):
    def fields(self, **overrides: object) -> dict[str, object]:
        fields: dict[str, object] = {
            "inventory": make_inventory(),
            "category": make_category(),
            "name": "Résistance fictive",
            "bin_code": "b-1",
        }
        fields.update(overrides)
        return fields

    def test_initial_quantity_is_recorded(self) -> None:
        user = get_user_model().objects.create_user("alice-fictive")
        item = create_item(quantity=Decimal("5"), performed_by=user, **self.fields())
        self.assertEqual(str(item.quantity), "5.00")
        self.assertQuantity(item, "5.00")
        self.assertEqual(item.bin_code, "B-1")

        movement = item.movements.get()
        self.assertEqual(movement.reason, MovementReason.INITIAL)
        self.assertEqual(str(movement.delta), "5.00")
        self.assertEqual(str(movement.quantity_after), "5.00")
        self.assertEqual(movement.performed_by, user)

    def test_empty_item_has_no_movement(self) -> None:
        for quantity in [{}, {"quantity": Decimal("0.00")}]:
            with self.subTest(quantity=quantity):
                item = create_item(**quantity, **self.fields())
                self.assertQuantity(item, "0.00")
                self.assertFalse(item.movements.exists())

    def test_invalid_input_creates_nothing(self) -> None:
        for overrides in [
            {"quantity": Decimal("-1.00")},
            {"quantity": Decimal("1.001")},
            {"bin_code": "A", "quantity": Decimal("1.00")},
            {"name": ""},
        ]:
            with self.subTest(**overrides):
                with self.assertRaises(ValidationError):
                    create_item(**self.fields(**overrides))
                self.assertFalse(InventoryItem.objects.exists())
                self.assertFalse(StockMovement.objects.exists())
