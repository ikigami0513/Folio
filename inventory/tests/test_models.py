"""Models of the inventory catalog: defaults, bin codes, low stock, constraints, photo.

Uploads go to a temporary MEDIA_ROOT (TemporaryMediaTestCase), never to media/.
"""
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload
from inventory.models import (
    MIN_STOCK_ALERT_NEGATIVE_MESSAGE,
    PHOTO_EXTENSIONS,
    QUANTITY_NEGATIVE_MESSAGE,
    Inventory,
    InventoryItem,
    ItemCategory,
    ItemCondition,
)
from inventory.services.locations import BIN_CODE_FORMAT_MESSAGE
from inventory.tests.factories import make_category, make_inventory, make_item


class CatalogModelTests(TestCase):
    def test_str_is_name(self) -> None:
        self.assertEqual(str(make_inventory()), "Atelier")
        self.assertEqual(str(make_category()), "Visserie")
        self.assertEqual(str(make_item(name="Écrou fictif")), "Écrou fictif")

    def test_defaults(self) -> None:
        item = make_item()
        item.refresh_from_db()
        self.assertTrue(item.inventory.is_active)
        self.assertTrue(item.category.is_active)
        self.assertEqual(str(item.quantity), "0.00")
        self.assertEqual(str(item.min_stock_alert), "0.00")
        self.assertEqual(item.unit, "pièce")
        self.assertEqual(item.condition, ItemCondition.NEW)
        self.assertFalse(item.photo)

    def test_condition_labels_in_french(self) -> None:
        self.assertEqual(
            ItemCondition.labels, ["Neuf", "Récupération", "Occasion", "À tester"]
        )

    def test_name_and_slug_unique(self) -> None:
        for model in [Inventory, ItemCategory]:
            model.objects.create(name="Cave", slug="cave")
            for fields in [
                {"name": "Cave", "slug": "cave-bis"},
                {"name": "Cave bis", "slug": "cave"},
            ]:
                with self.subTest(model=model.__name__, **fields):
                    with self.assertRaises(IntegrityError), transaction.atomic():
                        model.objects.create(**fields)

    def test_reverse_relations(self) -> None:
        item = make_item()
        self.assertQuerySetEqual(item.inventory.items.all(), [item])
        self.assertQuerySetEqual(item.category.items.all(), [item])

    def test_used_inventory_and_category_cannot_be_deleted(self) -> None:
        item = make_item()
        for parent in [item.inventory, item.category]:
            with self.subTest(parent=parent):
                with self.assertRaises(ProtectedError), transaction.atomic():
                    parent.delete()


class ItemLocationTests(TestCase):
    def test_create_normalizes_bin_code(self) -> None:
        item = make_item(bin_code="a-4-2")
        item.refresh_from_db()
        self.assertEqual(item.bin_code, "A-4-2")

    def test_create_refuses_invalid_bin_code(self) -> None:
        with self.assertRaises(ValidationError):
            make_item(bin_code="A 4-2")
        self.assertFalse(InventoryItem.objects.exists())

    def test_update_refuses_invalid_bin_code(self) -> None:
        item = make_item()
        item.bin_code = "A"
        with self.assertRaises(ValidationError):
            item.save()
        item.refresh_from_db()
        self.assertEqual(item.bin_code, "A-4-2")

    def test_full_clean_normalizes_bin_code(self) -> None:
        item = make_item()
        item.bin_code = " b-12 "
        item.full_clean()
        self.assertEqual(item.bin_code, "B-12")

    def test_full_clean_reports_error_on_bin_code(self) -> None:
        item = make_item()
        item.bin_code = "A"
        with self.assertRaises(ValidationError) as caught:
            item.full_clean()
        self.assertEqual(
            caught.exception.message_dict, {"bin_code": [BIN_CODE_FORMAT_MESSAGE]}
        )

    def test_full_location_and_cabinet_code(self) -> None:
        item = make_item()
        self.assertEqual(item.full_location, "Atelier / A-4-2")
        self.assertEqual(item.cabinet_code, "A")


class ItemStockTests(TestCase):
    def test_is_low_stock(self) -> None:
        for quantity, threshold, expected in [
            ("0.00", "0.00", False),
            ("5.00", "0.00", False),
            ("0.00", "2.00", True),
            ("1.99", "2.00", True),
            ("2.00", "2.00", True),
            ("2.01", "2.00", False),
        ]:
            with self.subTest(quantity=quantity, threshold=threshold):
                item = InventoryItem(
                    quantity=Decimal(quantity), min_stock_alert=Decimal(threshold)
                )
                self.assertIs(item.is_low_stock, expected)

    def test_negative_values_refused_by_database(self) -> None:
        for field in ["quantity", "min_stock_alert"]:
            with self.subTest(field=field):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    make_item(**{field: Decimal("-0.01")})
        self.assertFalse(InventoryItem.objects.exists())

    def test_negative_values_explained_in_french(self) -> None:
        for field, message in [
            ("quantity", QUANTITY_NEGATIVE_MESSAGE),
            ("min_stock_alert", MIN_STOCK_ALERT_NEGATIVE_MESSAGE),
        ]:
            with self.subTest(field=field):
                item = make_item()
                setattr(item, field, Decimal("-0.01"))
                with self.assertRaises(ValidationError) as caught:
                    item.full_clean()
                self.assertEqual(caught.exception.messages, [message])


class ItemFilesTests(TemporaryMediaTestCase):
    def stored_files(self) -> set[Path]:
        """Return every file under MEDIA_ROOT (not rolled back between tests)."""
        return {path for path in Path(settings.MEDIA_ROOT).rglob("*") if path.is_file()}

    def test_photo_path(self) -> None:
        item = make_item(photo=upload("Photo Atelier.JPG"))
        self.assertRegex(item.photo.name, r"\Ainventory/atelier/[0-9a-f]{8}\.jpg\Z")
        self.assertIn(Path(settings.MEDIA_ROOT, item.photo.name), self.stored_files())

    def test_unchecked_slug_never_shapes_a_path(self) -> None:
        # objects.create() skips field validators: the upload path checks itself.
        inventory = make_inventory(name="Piège", slug="../x")
        before = self.stored_files()
        with self.assertRaises(ValidationError), transaction.atomic():
            make_item(inventory=inventory, photo=upload("photo.jpg"))
        self.assertFalse(InventoryItem.objects.exists())
        self.assertEqual(self.stored_files(), before)

    def test_invalid_bin_code_writes_no_photo(self) -> None:
        before = self.stored_files()
        with self.assertRaises(ValidationError):
            make_item(bin_code="A", photo=upload("photo.jpg"))
        self.assertEqual(self.stored_files(), before)

    def build(self, filename: str) -> InventoryItem:
        """Return an unsaved item, for full_clean() only (nothing hits the disk)."""
        return InventoryItem(
            inventory=make_inventory(),
            category=make_category(),
            name="Vis fictive",
            bin_code="A-4-2",
            photo=upload(filename),
        )

    def test_allowed_photo_extensions_accepted(self) -> None:
        for extension in PHOTO_EXTENSIONS:
            with self.subTest(extension=extension):
                self.build(f"photo.{extension}").full_clean()

    def test_other_photo_extensions_refused(self) -> None:
        for filename in ["photo.svg", "photo.pdf", "sans_extension"]:
            with self.subTest(filename=filename):
                with self.assertRaises(ValidationError) as caught:
                    self.build(filename).full_clean()
                self.assertEqual(list(caught.exception.message_dict), ["photo"])

    def test_linked_documents(self) -> None:
        item = make_item()
        document = make_document(title="Notice fictive")
        item.documents.add(document)
        self.assertQuerySetEqual(document.inventory_items.all(), [item])
