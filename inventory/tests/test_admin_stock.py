"""Stock changes and their history in the admin, through the test client (fictitious data)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from inventory.forms import QUANTITY_NOT_POSITIVE_MESSAGE
from inventory.models import (
    QUANTITY_NEGATIVE_MESSAGE,
    InventoryItem,
    MovementReason,
    StockMovement,
)
from inventory.services.stock import STOCK_UNCHANGED_MESSAGE, adjust_stock
from inventory.tests.factories import make_inventory, make_item

User = get_user_model()

CHANGELIST_URL = reverse("admin:inventory_inventoryitem_changelist")
MOVEMENTS_URL = reverse("admin:inventory_stockmovement_changelist")


def adjust_url(pk: int) -> str:
    return reverse("admin:inventory_inventoryitem_adjust_stock", args=[pk])


def change_url(item: InventoryItem) -> str:
    return reverse("admin:inventory_inventoryitem_change", args=[item.pk])


def message_texts(response) -> list[str]:
    return [str(message) for message in get_messages(response.wsgi_request)]


class StockAdminMixin:
    """Logs a superuser in and creates an item holding 5.00 (no test method: safe to share)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )
        cls.item = make_item(quantity=Decimal("5.00"))

    def setUp(self) -> None:
        self.client.force_login(self.admin_user)

    def login_with(self, *codenames: str) -> None:
        user = User.objects.create_user(username="lecteur", is_staff=True)
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        self.client.force_login(user)

    def assertQuantity(self, expected: str, item: InventoryItem | None = None) -> None:
        """Compare the stored quantity as text, so that cents are checked too."""
        stored = InventoryItem.objects.get(pk=(item or self.item).pk)
        self.assertEqual(str(stored.quantity), expected)

    def assertNothingWritten(self) -> None:
        self.assertQuantity("5.00")
        self.assertFalse(StockMovement.objects.exists())


class AdjustStockPageTests(StockAdminMixin, TestCase):
    def post(self, operation: str, quantity: str, note: str = ""):
        return self.client.post(
            adjust_url(self.item.pk),
            {"operation": operation, "quantity": quantity, "reference_note": note},
        )

    def test_page_shows_the_item(self) -> None:
        response = self.client.get(adjust_url(self.item.pk))
        self.assertContains(response, "Vis M3x10 fictive")
        self.assertContains(response, "Atelier / A-4-2")
        self.assertContains(response, "5,00 pièce")

    def test_each_operation(self) -> None:
        for operation, typed, delta, after, reason in [
            ("ENTRY", "100", "100.00", "105.00", MovementReason.RESTOCK),
            ("EXIT", "2.50", "-2.50", "102.50", MovementReason.CONSUMED),
            ("COUNT", "40", "-62.50", "40.00", MovementReason.ADJUSTMENT),
            ("COUNT", "41.25", "1.25", "41.25", MovementReason.ADJUSTMENT),
            ("COUNT", "0", "-41.25", "0.00", MovementReason.ADJUSTMENT),
        ]:
            with self.subTest(operation=operation, typed=typed):
                count = StockMovement.objects.count()
                response = self.post(operation, typed, note="Note fictive")
                self.assertRedirects(
                    response, change_url(self.item), fetch_redirect_response=False
                )
                self.assertQuantity(after)
                self.assertEqual(StockMovement.objects.count(), count + 1)
                movement = StockMovement.objects.first()
                self.assertEqual(movement.item, self.item)
                self.assertEqual(str(movement.delta), delta)
                self.assertEqual(str(movement.quantity_after), after)
                self.assertEqual(movement.reason, reason)
                self.assertEqual(movement.performed_by, self.admin_user)
                self.assertEqual(movement.reference_note, "Note fictive")

    def test_success_message_gives_the_new_quantity(self) -> None:
        response = self.post("ENTRY", "2.5")
        self.assertEqual(
            message_texts(response), ["Vis M3x10 fictive : 7,50 pièce en stock."]
        )

    def test_inactive_item_can_be_adjusted(self) -> None:
        InventoryItem.objects.update(is_active=False)
        self.post("COUNT", "0")
        self.assertQuantity("0.00")

    def test_bad_input_refused_under_its_field(self) -> None:
        for operation, quantity, field, message in [
            ("ENTRY", "0", "quantity", QUANTITY_NOT_POSITIVE_MESSAGE),
            ("EXIT", "0.00", "quantity", QUANTITY_NOT_POSITIVE_MESSAGE),
            ("ENTRY", "-1", "quantity", QUANTITY_NEGATIVE_MESSAGE),
            ("EXIT", "-1", "quantity", QUANTITY_NEGATIVE_MESSAGE),
            ("COUNT", "-1", "quantity", QUANTITY_NEGATIVE_MESSAGE),
            ("ENTRY", "1.001", "quantity", None),
            ("ENTRY", "NaN", "quantity", None),
            ("COUNT", "", "quantity", None),
            ("UNKNOWN", "1", "operation", None),
            ("", "1", "operation", None),
        ]:
            with self.subTest(operation=operation, quantity=quantity):
                response = self.post(operation, quantity)
                self.assertEqual(response.status_code, 200)
                form = response.context["form"]
                self.assertEqual(list(form.errors), [field])
                if message:
                    self.assertFormError(form, field, message)
                self.assertNothingWritten()

    def test_too_long_note_refused(self) -> None:
        response = self.post("ENTRY", "1", note="x" * 256)
        self.assertEqual(list(response.context["form"].errors), ["reference_note"])
        self.assertNothingWritten()

    def test_service_refusals_shown_above_the_form(self) -> None:
        for operation, quantity, expected in [
            ("EXIT", "5.01", "Stock insuffisant"),
            ("COUNT", "5", STOCK_UNCHANGED_MESSAGE),
            # Valid by itself, but the resulting quantity exceeds max_digits.
            ("ENTRY", "99999999.99", "10 chiffres"),
        ]:
            with self.subTest(operation=operation, quantity=quantity):
                response = self.post(operation, quantity)
                self.assertEqual(response.status_code, 200)
                errors = response.context["form"].non_field_errors()
                self.assertEqual(len(errors), 1)
                self.assertIn(expected, errors[0])
                self.assertContains(response, errors[0], html=False)
                self.assertNothingWritten()

    def test_empty_post_is_refused(self) -> None:
        response = self.client.post(adjust_url(self.item.pk))
        self.assertEqual(response.status_code, 200)
        self.assertNothingWritten()

    def test_unknown_item_not_found(self) -> None:
        self.assertEqual(self.client.get(adjust_url(0)).status_code, 404)
        self.assertEqual(self.client.post(adjust_url(0)).status_code, 404)

    def test_refused_without_change_permission(self) -> None:
        self.login_with("view_inventoryitem", "add_inventoryitem")
        self.assertEqual(self.client.get(adjust_url(self.item.pk)).status_code, 403)
        self.assertEqual(self.post("ENTRY", "1").status_code, 403)
        self.assertNothingWritten()

    def test_link_shown_to_users_allowed_to_change(self) -> None:
        url = adjust_url(self.item.pk)
        for page in [CHANGELIST_URL, change_url(self.item)]:
            with self.subTest(page=page):
                self.assertContains(self.client.get(page), url)
        add_page = self.client.get(reverse("admin:inventory_inventoryitem_add"))
        self.assertNotContains(add_page, "adjust-stock")

    def test_link_hidden_without_change_permission(self) -> None:
        self.login_with("view_inventoryitem")
        for page in [CHANGELIST_URL, change_url(self.item)]:
            with self.subTest(page=page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "adjust-stock")


class UnitActionTests(StockAdminMixin, TestCase):
    ACTIONS = ["remove_one_unit", "add_one_unit"]

    def run_action(self, action: str, *items: InventoryItem):
        return self.client.post(
            CHANGELIST_URL, {"action": action, "_selected_action": [i.pk for i in items]}
        )

    def test_one_unit_moved(self) -> None:
        for action, after, delta, reason in [
            ("remove_one_unit", "4.00", "-1.00", MovementReason.CONSUMED),
            ("add_one_unit", "5.00", "1.00", MovementReason.RESTOCK),
        ]:
            with self.subTest(action=action):
                response = self.run_action(action, self.item)
                self.assertEqual(response.status_code, 302)
                self.assertQuantity(after)
                movement = StockMovement.objects.first()
                self.assertEqual(str(movement.delta), delta)
                self.assertEqual(movement.reason, reason)
                self.assertEqual(movement.performed_by, self.admin_user)
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_empty_item_does_not_stop_the_others(self) -> None:
        # Sorted by name: the refused item comes first.
        empty = make_item(name="Article vide")
        response = self.run_action("remove_one_unit", self.item, empty)
        self.assertQuantity("4.00")
        self.assertQuantity("0.00", empty)
        self.assertEqual(StockMovement.objects.get().item, self.item)
        refusal, success = message_texts(response)
        self.assertIn("Stock insuffisant pour « Article vide »", refusal)
        self.assertEqual(success, "1 unité retirée sur 1 article(s).")

    def test_hidden_and_without_effect_without_change_permission(self) -> None:
        # The delete permission keeps an action menu on the page.
        self.login_with("view_inventoryitem", "delete_inventoryitem")
        form = self.client.get(CHANGELIST_URL).context["action_form"]
        offered = [value for value, _ in form.fields["action"].choices]
        self.assertIn("delete_selected", offered)
        for action in self.ACTIONS:
            with self.subTest(action=action):
                self.assertNotIn(action, offered)
                self.run_action(action, self.item)
                self.assertNothingWritten()


class ItemHistoryTests(StockAdminMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.entry = adjust_stock(
            self.item.pk, Decimal("3.00"), MovementReason.RESTOCK, performed_by=self.admin_user
        )
        self.exit = adjust_stock(
            self.item.pk, Decimal("-2.00"), MovementReason.CONSUMED, reference_note="Note fictive"
        )

    def test_movements_listed_newest_first_and_read_only(self) -> None:
        response = self.client.get(change_url(self.item))
        (inline,) = response.context["inline_admin_formsets"]
        rows = [form.instance for form in inline.formset.forms]
        self.assertEqual(rows, [self.exit, self.entry])
        self.assertFalse(inline.has_add_permission)
        self.assertFalse(inline.has_change_permission)
        self.assertFalse(inline.has_delete_permission)
        content = response.content.decode()
        self.assertLess(content.index("-2,00"), content.index("+3,00"))
        self.assertContains(response, "Note fictive")
        # Only the formset counters may be inputs.
        self.assertContains(response, 'name="movements-TOTAL_FORMS"')
        for field in ["delta", "quantity_after", "reason", "reference_note", "DELETE"]:
            self.assertNotContains(response, f'name="movements-0-{field}"')

    def test_posted_movements_are_ignored(self) -> None:
        self.client.post(
            change_url(self.item),
            {
                "inventory": self.item.inventory_id,
                "bin_code": "A-4-2",
                "name": "Vis renommée",
                "category": self.item.category_id,
                "unit": "pièce",
                "min_stock_alert": "0",
                "condition": "NEW",
                "movements-TOTAL_FORMS": "3",
                "movements-INITIAL_FORMS": "2",
                "movements-0-id": self.exit.pk,
                "movements-0-delta": "99",
                "movements-0-reason": "RESTOCK",
                "movements-0-DELETE": "on",
                "movements-2-delta": "99",
                "movements-2-quantity_after": "99",
                "movements-2-reason": "RESTOCK",
            },
        )
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, "Vis renommée")
        self.assertQuantity("6.00")
        deltas = [str(movement.delta) for movement in StockMovement.objects.all()]
        self.assertEqual(deltas, ["-2.00", "3.00"])

    def test_absent_from_the_add_page(self) -> None:
        response = self.client.get(reverse("admin:inventory_inventoryitem_add"))
        self.assertEqual(response.context["inline_admin_formsets"], [])

    def test_query_count_does_not_depend_on_the_number_of_movements(self) -> None:
        url = change_url(self.item)
        self.client.get(url)  # fills the one-off caches
        with CaptureQueriesContext(connection) as two_movements:
            self.client.get(url)
        for _ in range(5):
            adjust_stock(
                self.item.pk,
                Decimal("1"),
                MovementReason.RESTOCK,
                performed_by=self.admin_user,
            )
        with self.assertNumQueries(len(two_movements)):
            self.client.get(url)


class MovementAdminTests(StockAdminMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.movement = adjust_stock(
            self.item.pk, Decimal("3.00"), MovementReason.RESTOCK, performed_by=self.admin_user
        )

    def listed(self, **params: str) -> list[StockMovement]:
        response = self.client.get(MOVEMENTS_URL, params)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)

    def test_list_and_detail_render(self) -> None:
        self.assertContains(self.client.get(MOVEMENTS_URL), "+3,00")
        url = reverse("admin:inventory_stockmovement_change", args=[self.movement.pk])
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_read_only(self) -> None:
        pk = self.movement.pk
        add_url = reverse("admin:inventory_stockmovement_add")
        detail_url = reverse("admin:inventory_stockmovement_change", args=[pk])
        delete_url = reverse("admin:inventory_stockmovement_delete", args=[pk])
        for response in [
            self.client.get(add_url),
            self.client.post(add_url, {"delta": "1"}),
            self.client.post(detail_url, {"delta": "1"}),
            self.client.get(delete_url),
            self.client.post(delete_url, {"post": "yes"}),
        ]:
            with self.subTest(path=response.request["PATH_INFO"]):
                self.assertEqual(response.status_code, 403)
        self.client.post(
            MOVEMENTS_URL,
            {"action": "delete_selected", "_selected_action": [pk], "post": "yes"},
        )
        self.assertEqual(str(StockMovement.objects.get().delta), "3.00")

    def test_filters_and_search(self) -> None:
        other = make_item(
            name="Relais fictif",
            reference="REF-42",
            inventory=make_inventory("Cave", "cave"),
            quantity=Decimal("2.00"),
        )
        found = adjust_stock(other.pk, Decimal("-1"), MovementReason.CONSUMED)
        for params in [
            {"reason__exact": "CONSUMED"},
            {"item__inventory__id__exact": str(other.inventory_id)},
            {"q": "relais"},
            {"q": "ref-42"},
        ]:
            with self.subTest(params=params):
                self.assertEqual(self.listed(**params), [found])

    def test_query_count_does_not_depend_on_the_number_of_movements(self) -> None:
        self.client.get(MOVEMENTS_URL)  # fills the one-off caches
        with CaptureQueriesContext(connection) as one_movement:
            self.client.get(MOVEMENTS_URL)
        for number in range(5):
            item = make_item(name=f"Article fictif {number}")
            author = User.objects.create_user(username=f"auteur-{number}")
            adjust_stock(item.pk, Decimal("1"), MovementReason.RESTOCK, performed_by=author)
        with self.assertNumQueries(len(one_movement)):
            self.client.get(MOVEMENTS_URL)
