"""Admin of the catalog, through the test client (fictitious data only).

Uploads go to a temporary MEDIA_ROOT (TemporaryMediaTestCase), never to media/.
"""
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from documents.tests.base import TemporaryMediaTestCase
from documents.tests.factories import make_document, upload
from inventory.models import (
    QUANTITY_NEGATIVE_MESSAGE,
    Inventory,
    InventoryItem,
    ItemCategory,
    ItemCondition,
    MovementReason,
    StockMovement,
)
from inventory.services.locations import BIN_CODE_FORMAT_MESSAGE
from inventory.services.stock import create_item
from inventory.tests.factories import make_category, make_inventory, make_item

User = get_user_model()

CHANGELIST_URL = reverse("admin:inventory_inventoryitem_changelist")
ADD_URL = reverse("admin:inventory_inventoryitem_add")


def change_url(item: InventoryItem) -> str:
    return reverse("admin:inventory_inventoryitem_change", args=[item.pk])


def item_data(**overrides: object) -> dict[str, object]:
    """Return what the browser posts for a valid fictitious item."""
    data: dict[str, object] = {
        "inventory": make_inventory().pk,
        "bin_code": "a-4-2",
        "name": "Vis M3x10 fictive",
        "category": make_category().pk,
        "quantity": "5",
        "unit": "pièce",
        "min_stock_alert": "0",
        "condition": ItemCondition.NEW,
        "is_active": "on",
    }
    data.update(overrides)
    return data


class AdminLoginMixin:
    """Logs a superuser in (no test method: safe to share)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)


class CatalogPagesTests(AdminLoginMixin, TestCase):
    def test_pages_render(self) -> None:
        item = make_item()
        for model, instance in [
            ("inventory", item.inventory),
            ("itemcategory", item.category),
            ("inventoryitem", item),
        ]:
            urls = [
                reverse(f"admin:inventory_{model}_changelist"),
                reverse(f"admin:inventory_{model}_add"),
                reverse(f"admin:inventory_{model}_change", args=[instance.pk]),
            ]
            for url in urls:
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    def test_slug_prepopulated_from_name(self) -> None:
        for model in ["inventory", "itemcategory"]:
            with self.subTest(model=model):
                response = self.client.get(reverse(f"admin:inventory_{model}_add"))
                prepopulated = response.context["adminform"].prepopulated_fields
                self.assertEqual(
                    [
                        (entry["field"].name, [source.name for source in entry["dependencies"]])
                        for entry in prepopulated
                    ],
                    [("slug", ["name"])],
                )

    def test_places_and_categories_searched_and_filtered(self) -> None:
        for model, name in [(Inventory, "inventory"), (ItemCategory, "itemcategory")]:
            with self.subTest(model=name):
                kept = model.objects.create(name="Cave fictive", slug="cave")
                retired = model.objects.create(name="Grenier", slug="grenier", is_active=False)
                url = reverse(f"admin:inventory_{name}_changelist")
                for params, expected in [
                    ({"q": "cave"}, [kept]),
                    ({"is_active__exact": "0"}, [retired]),
                ]:
                    rows = self.client.get(url, params).context["cl"].result_list
                    self.assertEqual(list(rows), expected)


class ItemAddTests(AdminLoginMixin, TemporaryMediaTestCase):
    def assertRefused(self, data: dict[str, object]) -> dict[str, list[str]]:
        """Post an invalid item, check nothing is written, return the form errors."""
        response = self.client.post(ADD_URL, data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InventoryItem.objects.exists())
        self.assertFalse(StockMovement.objects.exists())
        return response.context["adminform"].form.errors

    def test_quantity_recorded_as_initial_movement(self) -> None:
        response = self.client.post(ADD_URL, item_data())
        self.assertRedirects(response, CHANGELIST_URL)
        item = InventoryItem.objects.get()
        self.assertEqual(item.quantity, Decimal("5.00"))
        self.assertEqual(item.bin_code, "A-4-2")
        movement = StockMovement.objects.get()
        self.assertEqual(movement.item, item)
        self.assertEqual(movement.delta, Decimal("5.00"))
        self.assertEqual(movement.quantity_after, Decimal("5.00"))
        self.assertEqual(movement.reason, MovementReason.INITIAL)
        self.assertEqual(movement.performed_by, self.admin_user)

    def test_every_typed_field_is_kept(self) -> None:
        # All different from the defaults: none may be lost on the way to create_item.
        typed = {
            "reference": "REF-FICTIVE",
            "unit": "mètre",
            "min_stock_alert": "2.50",
            "condition": ItemCondition.SALVAGED,
            "specs": "Caractéristiques fictives",
            "datasheet_url": "https://example.com/fiche.pdf",
        }
        data = item_data(**typed)
        del data["is_active"]  # an unchecked box is not posted
        self.client.post(ADD_URL, data)
        item = InventoryItem.objects.get()
        for name, value in typed.items():
            with self.subTest(field=name):
                self.assertEqual(str(getattr(item, name)), value)
        self.assertFalse(item.is_active)
        self.assertEqual(item.inventory, make_inventory())
        self.assertEqual(item.category, make_category())

    def test_zero_quantity_records_no_movement(self) -> None:
        self.client.post(ADD_URL, item_data(quantity="0"))
        self.assertEqual(InventoryItem.objects.get().quantity, Decimal("0.00"))
        self.assertFalse(StockMovement.objects.exists())

    def test_documents_linked_and_history_points_to_the_item(self) -> None:
        document = make_document(title="Notice fictive")
        make_document(title="Autre notice fictive")
        self.client.post(ADD_URL, item_data(documents=[document.pk]))
        item = InventoryItem.objects.get()
        self.assertQuerySetEqual(item.documents.all(), [document])
        self.assertEqual(LogEntry.objects.get().object_id, str(item.pk))

    def test_continue_editing_redirects_to_the_new_item(self) -> None:
        response = self.client.post(ADD_URL, item_data(_continue="1"))
        self.assertRedirects(response, change_url(InventoryItem.objects.get()))

    def test_photo_stored_under_the_inventory(self) -> None:
        # The form opens the file with Pillow: a real image is needed.
        content = BytesIO()
        Image.new("RGB", (1, 1)).save(content, format="PNG")
        self.client.post(
            ADD_URL, item_data(photo=upload("Photo Atelier.PNG", content.getvalue()))
        )
        item = InventoryItem.objects.get()
        self.assertRegex(item.photo.name, r"\Ainventory/atelier/[0-9a-f]{8}\.png\Z")
        stored = Path(settings.MEDIA_ROOT, item.photo.name)
        self.assertEqual(stored.read_bytes(), content.getvalue())
        self.assertEqual(len(list(stored.parent.iterdir())), 1)

    def test_invalid_bin_code_refused_under_its_field(self) -> None:
        errors = self.assertRefused(item_data(bin_code="A 4-2"))
        self.assertEqual(errors, {"bin_code": [BIN_CODE_FORMAT_MESSAGE]})

    def test_negative_quantity_refused_above_the_form(self) -> None:
        errors = self.assertRefused(item_data(quantity="-1"))
        self.assertEqual(errors, {"__all__": [QUANTITY_NEGATIVE_MESSAGE]})


class ItemChangeTests(AdminLoginMixin, TestCase):
    def test_posted_quantity_is_ignored(self) -> None:
        item = create_item(
            name="Vis fictive",
            bin_code="A-4-2",
            inventory=make_inventory(),
            category=make_category(),
            quantity=Decimal("5.00"),
        )
        # The read-only history still renders its formset counters in the page.
        counters = {"movements-TOTAL_FORMS": "1", "movements-INITIAL_FORMS": "1"}
        response = self.client.post(
            change_url(item), item_data(name="Vis renommée", quantity="99", **counters)
        )
        self.assertRedirects(response, CHANGELIST_URL)
        item.refresh_from_db()
        self.assertEqual(item.name, "Vis renommée")
        self.assertEqual(item.quantity, Decimal("5.00"))
        self.assertEqual(StockMovement.objects.count(), 1)  # the INITIAL one

    def test_quantity_field_only_on_the_add_page(self) -> None:
        add_form = self.client.get(ADD_URL).context["adminform"].form
        self.assertIn("quantity", add_form.fields)
        change_form = self.client.get(change_url(make_item())).context["adminform"].form
        self.assertNotIn("quantity", change_form.fields)


class ItemListTests(AdminLoginMixin, TestCase):
    def listed(self, **params: str) -> list[InventoryItem]:
        """Rows shown by the changelist for the given query parameters."""
        response = self.client.get(CHANGELIST_URL, params)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)

    def test_search(self) -> None:
        found = make_item(
            name="Relais fictif",
            reference="REF-42",
            bin_code="B-7",
            specs="Bobine 5 V",
            inventory=make_inventory("Cave", "cave"),
        )
        make_item()
        for text in ["relais", "ref-42", "b-7", "bobine", "cave"]:
            with self.subTest(text=text):
                self.assertEqual(self.listed(q=text), [found])

    def test_field_filters(self) -> None:
        found = make_item(
            inventory=make_inventory("Cave", "cave"),
            category=make_category("Outillage", "outillage"),
            condition=ItemCondition.USED,
            is_active=False,
        )
        make_item()
        for params in [
            {"inventory__id__exact": str(found.inventory_id)},
            {"category__id__exact": str(found.category_id)},
            {"condition__exact": "USED"},
            {"is_active__exact": "0"},
        ]:
            with self.subTest(params=params):
                self.assertEqual(self.listed(**params), [found])

    def make_stock_levels(self) -> None:
        for name, quantity, threshold, is_active in [
            ("A sous le seuil", "1", "2", True),
            ("B au seuil", "2", "2", True),
            ("C inactif", "1", "2", False),
            ("D au-dessus", "3", "2", True),
            ("E seuil nul", "0", "0", True),
        ]:
            make_item(
                name=name,
                quantity=Decimal(quantity),
                min_stock_alert=Decimal(threshold),
                is_active=is_active,
            )

    def test_low_stock_filter_follows_the_model_rule(self) -> None:
        self.make_stock_levels()
        low = self.listed(low_stock="yes")
        self.assertEqual(
            [item.name for item in low], ["A sous le seuil", "B au seuil", "C inactif"]
        )
        self.assertTrue(all(item.is_low_stock for item in low))
        enough = self.listed(low_stock="no")
        self.assertEqual([item.name for item in enough], ["D au-dessus", "E seuil nul"])
        self.assertFalse(any(item.is_low_stock for item in enough))

    def test_low_stock_and_active_filters_combine(self) -> None:
        self.make_stock_levels()
        rows = self.listed(low_stock="yes", is_active__exact="1")
        self.assertEqual([item.name for item in rows], ["A sous le seuil", "B au seuil"])

    def test_low_stock_badge(self) -> None:
        self.make_stock_levels()
        response = self.client.get(CHANGELIST_URL)
        model_admin = response.context["cl"].model_admin
        for item in response.context["cl"].result_list:
            with self.subTest(item=item.name):
                expected = ("low", "Stock bas") if item.is_low_stock else ""
                self.assertEqual(model_admin.low_stock_display(item), expected)
        # The filter panel also says "Stock bas": count what the badges add to it.
        badges = response.content.decode().count("Stock bas")
        InventoryItem.objects.update(min_stock_alert=Decimal("0.00"))
        without = self.client.get(CHANGELIST_URL).content.decode().count("Stock bas")
        self.assertEqual(badges - without, 3)

    def test_quantity_shown_with_its_unit(self) -> None:
        make_item(quantity=Decimal("2.50"), unit="mètre")
        self.assertContains(self.client.get(CHANGELIST_URL), "2,50 mètre")

    def test_query_count_does_not_depend_on_the_number_of_items(self) -> None:
        places = [make_inventory(), make_inventory("Cave", "cave")]
        categories = [make_category(), make_category("Outillage", "outillage")]
        make_item()
        self.client.get(CHANGELIST_URL)  # fills the one-off caches
        with CaptureQueriesContext(connection) as one_item:
            self.client.get(CHANGELIST_URL)
        for number in range(6):
            make_item(inventory=places[number % 2], category=categories[number % 2])
        with self.assertNumQueries(len(one_item)):
            self.client.get(CHANGELIST_URL)


class ItemDeleteTests(AdminLoginMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.item = create_item(
            name="Vis fictive",
            bin_code="A-4-2",
            inventory=make_inventory(),
            category=make_category(),
            quantity=Decimal("5.00"),
        )

    def test_moved_item_refused_by_the_delete_page(self) -> None:
        url = reverse("admin:inventory_inventoryitem_delete", args=[self.item.pk])
        for response in [self.client.get(url), self.client.post(url, {"post": "yes"})]:
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["protected"])
            # Otherwise the page would blame a missing permission instead.
            self.assertFalse(response.context["perms_lacking"])
            self.assertContains(response, "Mouvement de stock: ")
        self.assertTrue(InventoryItem.objects.filter(pk=self.item.pk).exists())

    def test_moved_item_refused_by_the_bulk_action(self) -> None:
        response = self.client.post(
            CHANGELIST_URL,
            {"action": "delete_selected", "_selected_action": [self.item.pk], "post": "yes"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["protected"])
        self.assertFalse(response.context["perms_lacking"])
        self.assertTrue(InventoryItem.objects.filter(pk=self.item.pk).exists())

    def test_item_that_never_moved_is_deleted(self) -> None:
        item = make_item(name="Article vide")
        url = reverse("admin:inventory_inventoryitem_delete", args=[item.pk])
        self.assertRedirects(self.client.post(url, {"post": "yes"}), CHANGELIST_URL)
        self.assertFalse(InventoryItem.objects.filter(pk=item.pk).exists())


class SidebarInventoryEntriesTests(TestCase):
    TITLES = ["Articles", "Mouvements de stock", "Inventaires", "Catégories d'articles"]
    VIEW_CODENAMES = [
        "view_inventoryitem",
        "view_stockmovement",
        "view_inventory",
        "view_itemcategory",
    ]

    @staticmethod
    def entries(response) -> dict[str, dict]:
        """Entries of the inventory group of the sidebar, by title."""
        group = next(
            group
            for group in response.context["sidebar_navigation"]
            if group["title"] == "Inventaire & Stock"
        )
        return {item["title"]: item for item in group["items"]}

    def login_with(self, *codenames: str) -> None:
        user = User.objects.create_user(username="lecteur", is_staff=True)
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        self.client.force_login(user)

    def test_entries_shown_with_permissions(self) -> None:
        self.login_with(*self.VIEW_CODENAMES)
        entries = self.entries(self.client.get(reverse("admin:index")))
        self.assertEqual(list(entries), self.TITLES)
        for title, entry in entries.items():
            with self.subTest(title=title):
                self.assertTrue(entry["has_permission"])
                self.assertEqual(self.client.get(entry["link"]).status_code, 200)

    def test_entries_hidden_without_permission(self) -> None:
        self.login_with()
        entries = self.entries(self.client.get(reverse("admin:index")))
        for title in self.TITLES:
            with self.subTest(title=title):
                self.assertFalse(entries[title]["has_permission"])

    def test_only_the_current_entry_is_active(self) -> None:
        # Unfold compares by inclusion: "inventory" must not light up for "inventoryitem".
        self.login_with(*self.VIEW_CODENAMES)
        for title, entry in self.entries(self.client.get(reverse("admin:index"))).items():
            with self.subTest(page=title):
                on_page = self.entries(self.client.get(entry["link"]))
                active = [name for name, item in on_page.items() if item["active"]]
                self.assertEqual(active, [title])
