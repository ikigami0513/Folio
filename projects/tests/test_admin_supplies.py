"""Admin of the supplies: creation, read-only fields, actions and columns (ticket 017).

The rights shared with the other attached objects (lists, access, bulk
deletion, ``project`` choices, frozen ``project``) are tested with them in
``test_admin_children.py``.
"""
from decimal import Decimal

from django.contrib.auth.models import AbstractUser, Permission
from django.contrib.messages import get_messages
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from inventory.models import InventoryItem, MovementReason, StockMovement
from projects.models import ProjectRole, SupplyItem, SupplyStatus
from projects.tests.factories import (
    make_inventory_item,
    make_membership,
    make_project,
    make_supply,
    make_task,
)
from projects.tests.test_admin import staff

CHANGELIST_URL = reverse("admin:projects_supplyitem_changelist")
ADD_URL = reverse("admin:projects_supplyitem_add")

SUPPLY_PERMS = (
    "view_project",
    "view_supplyitem",
    "add_supplyitem",
    "change_supplyitem",
    "delete_supplyitem",
)
INVENTORY_PERMS = ("view_inventoryitem", "change_inventoryitem")


def change_url(supply: SupplyItem) -> str:
    return reverse("admin:projects_supplyitem_change", args=[supply.pk])


def with_inventory_perms(user: AbstractUser, *codenames: str) -> AbstractUser:
    """Add permissions of the inventory app to a user built by ``staff()``."""
    user.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="inventory", codename__in=codenames)
    )
    return user


class SupplyAdminMixin:
    """Project A (alice OWNER, bob EDITOR, carol VIEWER), project B (dave OWNER).

    Holds no ``test_*`` method, so nothing runs twice.
    """

    def setUp(self) -> None:
        super().setUp()
        self.alice = with_inventory_perms(staff("alice", *SUPPLY_PERMS), *INVENTORY_PERMS)
        self.bob = with_inventory_perms(staff("bob", *SUPPLY_PERMS), *INVENTORY_PERMS)
        self.carol = with_inventory_perms(staff("carol", *SUPPLY_PERMS), *INVENTORY_PERMS)
        self.dave = with_inventory_perms(staff("dave", *SUPPLY_PERMS), *INVENTORY_PERMS)
        self.project = make_project(name="Rack fictif", slug="rack-fictif")
        self.other = make_project(name="Atelier secret", slug="atelier-secret")
        make_membership(self.project, self.alice, ProjectRole.OWNER)
        make_membership(self.project, self.bob, ProjectRole.EDITOR)
        make_membership(self.project, self.carol, ProjectRole.VIEWER)
        make_membership(self.other, self.dave, ProjectRole.OWNER)
        self.task = make_task(self.project, title="Monter le rack")

    def supply_data(self, **overrides: str) -> dict[str, str]:
        data = {
            "project": str(self.project.pk),
            "task": "",
            "inventory_item": "",
            "name": "Vis M6",
            "quantity": "4.00",
            "unit": "pièce",
            "estimated_unit_price": "",
            "actual_unit_price": "",
            "status": SupplyStatus.TO_BUY,
            "supplier_name": "",
            "supplier_url": "",
            "notes": "",
        }
        data.update(overrides)
        return data

    def run_action(self, action: str, *supplies: SupplyItem):
        return self.client.post(
            CHANGELIST_URL,
            {"action": action, "_selected_action": [str(supply.pk) for supply in supplies]},
        )

    def messages_of(self, response, level_tag: str) -> list[str]:
        return [
            str(message)
            for message in get_messages(response.wsgi_request)
            if message.level_tag == level_tag
        ]

    def action_choices(self, user: AbstractUser) -> list[str]:
        self.client.force_login(user)
        response = self.client.get(CHANGELIST_URL)
        self.assertEqual(response.status_code, 200)
        return [name for name, _ in response.context["action_form"].fields["action"].choices]


class SupplyAddTests(SupplyAdminMixin, TestCase):
    def test_project_and_name_completed_by_the_service(self) -> None:
        item = make_inventory_item("Vis M6 inox", Decimal("50.00"))
        self.client.force_login(self.bob)
        response = self.client.post(
            ADD_URL,
            self.supply_data(
                project="", name="", task=str(self.task.pk), inventory_item=str(item.pk)
            ),
        )
        self.assertRedirects(response, CHANGELIST_URL)
        supply = SupplyItem.objects.get()
        self.assertEqual(supply.project, self.project)
        self.assertEqual(supply.task, self.task)
        self.assertEqual(supply.name, "Vis M6 inox")
        self.assertEqual(supply.inventory_item, item)

    def test_given_values_are_kept(self) -> None:
        item = make_inventory_item("Vis M6 inox")
        self.client.force_login(self.bob)
        self.client.post(ADD_URL, self.supply_data(inventory_item=str(item.pk)))
        self.assertEqual(SupplyItem.objects.get().name, "Vis M6")

    def test_neither_project_nor_task_writes_nothing(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(ADD_URL, self.supply_data(project=""))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("project"))
        self.assertFalse(SupplyItem.objects.exists())

    def test_no_name_without_item_writes_nothing(self) -> None:
        self.client.force_login(self.bob)
        response = self.client.post(ADD_URL, self.supply_data(name=""))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("name"))
        self.assertFalse(SupplyItem.objects.exists())

    def test_task_of_a_non_editable_project_refused(self) -> None:
        secret_task = make_task(self.other, title="Tâche confidentielle")
        self.client.force_login(self.bob)
        response = self.client.post(
            ADD_URL, self.supply_data(project="", task=str(secret_task.pk))
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["adminform"].form.has_error("task"))
        self.assertFalse(SupplyItem.objects.exists())

    def test_task_choices_limited_to_editable_projects(self) -> None:
        make_task(self.other, title="Tâche confidentielle")
        self.client.force_login(self.bob)
        response = self.client.get(ADD_URL)
        form = response.context["adminform"].form
        self.assertEqual(list(form.fields["task"].queryset), [self.task])
        self.assertNotContains(response, "Tâche confidentielle")

    def test_taken_from_stock_never_offered(self) -> None:
        self.client.force_login(self.bob)
        supply = make_supply(self.project)
        for url in [ADD_URL, change_url(supply)]:
            with self.subTest(url=url):
                form = self.client.get(url).context["adminform"].form
                values = [value for value, _ in form.fields["status"].choices]
                self.assertNotIn(SupplyStatus.TAKEN_FROM_STOCK, values)
                self.assertIn(SupplyStatus.RECEIVED, values)
        response = self.client.post(
            ADD_URL, self.supply_data(status=SupplyStatus.TAKEN_FROM_STOCK)
        )
        self.assertTrue(response.context["adminform"].form.has_error("status"))
        self.assertEqual(SupplyItem.objects.count(), 1)


class TakenSupplyFormTests(SupplyAdminMixin, TestCase):
    def test_status_and_item_read_only_once_taken(self) -> None:
        item = make_inventory_item("Vis M6 inox", Decimal("10.00"))
        supply = make_supply(
            self.project, inventory_item=item, status=SupplyStatus.TAKEN_FROM_STOCK
        )
        other_item = make_inventory_item("Écrou M6")
        self.client.force_login(self.bob)
        form = self.client.get(change_url(supply)).context["adminform"].form
        self.assertNotIn("status", form.fields)
        self.assertNotIn("inventory_item", form.fields)
        self.assertIn("quantity", form.fields)
        response = self.client.post(
            change_url(supply),
            self.supply_data(
                quantity="3.00",
                status=SupplyStatus.TO_BUY,
                inventory_item=str(other_item.pk),
            ),
        )
        self.assertRedirects(response, CHANGELIST_URL)
        supply.refresh_from_db()
        self.assertEqual(supply.quantity, Decimal("3.00"))
        self.assertEqual(supply.status, SupplyStatus.TAKEN_FROM_STOCK)
        self.assertEqual(supply.inventory_item, item)
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("10.00"))

    def test_status_and_item_editable_before(self) -> None:
        supply = make_supply(self.project, status=SupplyStatus.RECEIVED)
        self.client.force_login(self.bob)
        form = self.client.get(change_url(supply)).context["adminform"].form
        self.assertIn("status", form.fields)
        self.assertIn("inventory_item", form.fields)


class ConsumeActionTests(SupplyAdminMixin, TestCase):
    def movements(self, item: InventoryItem) -> list[StockMovement]:
        return list(StockMovement.objects.filter(item=item, reason=MovementReason.PROJECT_USE))

    def test_withdrawal_lowers_stock_and_marks_supply(self) -> None:
        item = make_inventory_item("Vis M6 inox", Decimal("10.00"))
        supply = make_supply(self.project, inventory_item=item, quantity=Decimal("4.00"))
        self.client.force_login(self.bob)
        response = self.run_action("consume_from_inventory", supply)
        self.assertRedirects(response, CHANGELIST_URL)
        item.refresh_from_db()
        supply.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("6.00"))
        self.assertEqual(supply.status, SupplyStatus.TAKEN_FROM_STOCK)
        (movement,) = self.movements(item)
        self.assertEqual(movement.delta, Decimal("-4.00"))
        self.assertEqual(movement.performed_by, self.bob)
        self.assertEqual(len(self.messages_of(response, "success")), 1)

    def test_refusals_do_not_block_other_lines(self) -> None:
        scarce = make_inventory_item("Vis rare", Decimal("1.00"))
        plenty = make_inventory_item("Vis courante", Decimal("10.00"))
        short = make_supply(
            self.project, name="Trop de vis", inventory_item=scarce, quantity=Decimal("4.00")
        )
        unlinked = make_supply(self.project, name="Sans article")
        ok = make_supply(self.project, inventory_item=plenty, quantity=Decimal("2.00"))
        self.client.force_login(self.bob)
        response = self.run_action("consume_from_inventory", short, unlinked, ok)
        errors = self.messages_of(response, "error")
        self.assertEqual(len(errors), 2)
        self.assertTrue(any(message.startswith("Trop de vis :") for message in errors))
        scarce.refresh_from_db()
        plenty.refresh_from_db()
        short.refresh_from_db()
        ok.refresh_from_db()
        self.assertEqual(scarce.quantity, Decimal("1.00"))
        self.assertEqual(self.movements(scarce), [])
        self.assertEqual(short.status, SupplyStatus.TO_BUY)
        self.assertEqual(plenty.quantity, Decimal("8.00"))
        self.assertEqual(ok.status, SupplyStatus.TAKEN_FROM_STOCK)

    def test_read_only_project_skipped_with_a_warning(self) -> None:
        own = make_project(name="Projet de Carol", slug="projet-de-carol")
        make_membership(own, self.carol, ProjectRole.EDITOR)
        item = make_inventory_item("Vis M6 inox", Decimal("10.00"))
        read_only = make_supply(self.project, inventory_item=item)
        hers = make_supply(own, inventory_item=item)
        self.client.force_login(self.carol)
        response = self.run_action("consume_from_inventory", read_only, hers)
        read_only.refresh_from_db()
        hers.refresh_from_db()
        self.assertEqual(read_only.status, SupplyStatus.TO_BUY)
        self.assertEqual(hers.status, SupplyStatus.TAKEN_FROM_STOCK)
        (warning,) = self.messages_of(response, "warning")
        self.assertIn("1 fourniture(s) ignorée(s)", warning)

    def test_action_reserved_to_both_permissions(self) -> None:
        self.assertIn("consume_from_inventory", self.action_choices(self.bob))
        # delete_selected keeps the action menu: without any action, there is none.
        without_inventory = staff("frank", *SUPPLY_PERMS)
        without_change = with_inventory_perms(
            staff("grace", "view_project", "view_supplyitem", "delete_supplyitem"),
            *INVENTORY_PERMS,
        )
        item = make_inventory_item("Vis M6 inox", Decimal("10.00"))
        supply = make_supply(self.project, inventory_item=item)
        for user in [without_inventory, without_change]:
            make_membership(self.project, user, ProjectRole.OWNER)
            with self.subTest(user=user.username):
                self.assertNotIn("consume_from_inventory", self.action_choices(user))
                self.run_action("consume_from_inventory", supply)
                supply.refresh_from_db()
                self.assertEqual(supply.status, SupplyStatus.TO_BUY)
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("10.00"))


class StatusActionTests(SupplyAdminMixin, TestCase):
    def test_mark_ordered_then_received(self) -> None:
        supply = make_supply(self.project)
        self.client.force_login(self.bob)
        response = self.run_action("mark_ordered", supply)
        self.assertRedirects(response, CHANGELIST_URL)
        supply.refresh_from_db()
        self.assertEqual(supply.status, SupplyStatus.ORDERED)
        self.assertEqual(len(self.messages_of(response, "success")), 1)
        self.run_action("mark_received", supply)
        supply.refresh_from_db()
        self.assertEqual(supply.status, SupplyStatus.RECEIVED)

    def test_taken_supplies_skipped_with_a_warning(self) -> None:
        taken = make_supply(self.project, status=SupplyStatus.TAKEN_FROM_STOCK)
        open_supply = make_supply(self.project)
        self.client.force_login(self.bob)
        for action in ["mark_ordered", "mark_received"]:
            with self.subTest(action=action):
                response = self.run_action(action, taken, open_supply)
                taken.refresh_from_db()
                self.assertEqual(taken.status, SupplyStatus.TAKEN_FROM_STOCK)
                (warning,) = self.messages_of(response, "warning")
                self.assertIn("déjà prise(s) dans le stock", warning)
                # Shows, hence consumes, the stored messages before the next action.
                self.client.get(CHANGELIST_URL)
        open_supply.refresh_from_db()
        self.assertEqual(open_supply.status, SupplyStatus.RECEIVED)

    def test_read_only_project_skipped_with_a_warning(self) -> None:
        own = make_project(name="Projet de Carol", slug="projet-de-carol")
        make_membership(own, self.carol, ProjectRole.EDITOR)
        read_only = make_supply(self.project)
        hers = make_supply(own)
        self.client.force_login(self.carol)
        response = self.run_action("mark_ordered", read_only, hers)
        read_only.refresh_from_db()
        hers.refresh_from_db()
        self.assertEqual(read_only.status, SupplyStatus.TO_BUY)
        self.assertEqual(hers.status, SupplyStatus.ORDERED)
        (warning,) = self.messages_of(response, "warning")
        self.assertIn("1 fourniture(s) ignorée(s)", warning)

    def test_status_actions_reserved_to_change_permission(self) -> None:
        user = staff("frank", "view_project", "view_supplyitem", "delete_supplyitem")
        make_membership(self.project, user, ProjectRole.OWNER)
        choices = self.action_choices(user)
        self.assertNotIn("mark_ordered", choices)
        self.assertNotIn("mark_received", choices)


class SupplyColumnsTests(SupplyAdminMixin, TestCase):
    def test_columns(self) -> None:
        item = make_inventory_item("Vis M6 inox", Decimal("12.50"))
        make_supply(
            self.project,
            name="Vis du rack",
            inventory_item=item,
            quantity=Decimal("3.00"),
            unit="sachet",
            estimated_unit_price=Decimal("4.11"),
            actual_unit_price=Decimal("4.12"),
            supplier_name="Quincaillerie fictive",
            supplier_url="https://exemple.invalid/vis",
        )
        make_supply(self.project, name="Sans fournisseur", supplier_name="Magasin du coin")
        self.client.force_login(self.alice)
        response = self.client.get(CHANGELIST_URL)
        self.assertContains(response, "3,00 sachet")
        self.assertContains(response, "12,50 pièce")
        # Actual price wins over the estimate: 3 × 4,12.
        self.assertContains(response, "12,36 €")
        self.assertContains(response, "0,00 €")
        self.assertContains(
            response,
            '<a href="https://exemple.invalid/vis" target="_blank" rel="noopener noreferrer">'
            "Quincaillerie fictive</a>",
            html=True,
        )
        self.assertContains(response, "Magasin du coin")
        self.assertContains(response, "À acheter")

    def test_query_count_is_constant(self) -> None:
        self.client.force_login(self.alice)
        item = make_inventory_item("Vis M6 inox", Decimal("10.00"))
        make_supply(self.project, inventory_item=item, task=self.task)
        self.client.get(CHANGELIST_URL)  # fills the one-off caches
        with CaptureQueriesContext(connection) as one_supply:
            self.client.get(CHANGELIST_URL)
        # Read now: the capture slices the live query log, cleared by the next request.
        expected = len(one_supply)
        for number in range(2):
            project = make_project(name=f"Projet {number}", slug=f"projet-{number}")
            make_membership(project, self.alice, ProjectRole.OWNER)
            other_item = make_inventory_item(f"Article {number}", Decimal("5.00"))
            make_supply(project, inventory_item=other_item)
        response = self.client.get(CHANGELIST_URL)
        self.assertEqual(len(response.context["cl"].result_list), 3)
        with self.assertNumQueries(expected):
            self.client.get(CHANGELIST_URL)


class SupplySidebarTests(SupplyAdminMixin, TestCase):
    def test_entry_after_external_links(self) -> None:
        self.client.force_login(self.alice)
        response = self.client.get(CHANGELIST_URL)
        group = next(
            group
            for group in response.context["sidebar_navigation"]
            if group["title"] == "Projets & Chantiers"
        )
        titles = [item["title"] for item in group["items"]]
        self.assertEqual(titles.index("Fournitures"), titles.index("Liens externes") + 1)
        active = [item["title"] for item in group["items"] if item["active"]]
        self.assertEqual(active, ["Fournitures"])
