"""Figures of the Inventory section of the dashboard (``get_inventory_dashboard_context``).

Built through ``RequestFactory``: the context is tested without rendering a
template (the section itself comes with ticket 007).
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser, Permission
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from inventory.models import (
    Inventory,
    InventoryItem,
    ItemCondition,
    MovementReason,
    StockMovement,
)
from inventory.services.dashboard import (
    InventoryDashboard,
    get_inventory_dashboard_context,
)
from inventory.tests.factories import make_inventory, make_item

User = get_user_model()


def make_movement(item: InventoryItem, user: AbstractUser | None = None, days_ago: int = 0) -> StockMovement:
    """Insert a fictitious movement, backdated by ``days_ago`` days if asked."""
    movement = StockMovement.objects.create(
        item=item,
        delta=Decimal("1.00"),
        quantity_after=item.quantity,
        reason=MovementReason.RESTOCK,
        performed_by=user,
    )
    if days_ago:
        # auto_now_add ignores a value given at creation: backdate afterwards.
        StockMovement.objects.filter(pk=movement.pk).update(
            created_at=timezone.now() - timedelta(days=days_ago)
        )
        movement.refresh_from_db()
    return movement


class DashboardMixin(TestCase):
    """Shared helpers; holds no ``test_*`` method."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin-fictif", password="mot-de-passe-fictif"
        )

    def context(self, user: AbstractUser | None = None, **params: str) -> dict:
        request = RequestFactory().get("/admin/", params)
        request.user = user or self.admin_user
        return get_inventory_dashboard_context(request)

    def dashboard(self, user: AbstractUser | None = None, **params: str) -> InventoryDashboard:
        return self.context(user, **params)["inventory_dashboard"]

    def user_with(self, *codenames: str) -> AbstractUser:
        username = f"lecteur-fictif-{User.objects.count()}"
        user = User.objects.create_user(username=username, is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        return User.objects.get(pk=user.pk)  # fresh instance: empty permission cache

    def rows(self, dashboard: InventoryDashboard) -> list[tuple[str, int, int, int]]:
        return [
            (row.inventory.slug, row.item_count, row.in_stock_count, row.low_stock_count)
            for row in dashboard.rows
        ]


class EmptyDashboardTests(DashboardMixin):
    def test_empty_database(self) -> None:
        dashboard = self.dashboard()
        self.assertEqual(
            (dashboard.inventories, dashboard.rows, dashboard.low_stock_items,
             dashboard.recent_movements),
            ((), (), (), ()),
        )
        self.assertEqual(
            (dashboard.in_stock_count, dashboard.low_stock_count, dashboard.salvaged_count,
             dashboard.movements_last_7_days),
            (0, 0, 0, 0),
        )
        self.assertIsNone(dashboard.selected_inventory)
        self.assertFalse(dashboard.invalid_inventory)
        self.assertTrue(dashboard.can_view_movements)
        self.assertEqual(dashboard.selected_slug, "all")


class DashboardFiguresTests(DashboardMixin):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.workshop = make_inventory("Atelier", "atelier")
        cls.office = make_inventory("Bureau", "bureau")  # active, empty
        cls.cellar = make_inventory("Cave", "cave")
        cls.attic = make_inventory("Grenier", "grenier")
        Inventory.objects.filter(pk=cls.attic.pk).update(is_active=False)

        cls.screw = make_item(name="Vis fictive", quantity=Decimal("10.00"))
        cls.resistor = make_item(
            name="Résistance fictive", quantity=Decimal("2.00"),
            min_stock_alert=Decimal("5.00"), condition=ItemCondition.SALVAGED,
        )
        cls.empty = make_item(
            name="Condensateur fictif", quantity=Decimal("0.00"),
            condition=ItemCondition.SALVAGED,
        )
        cls.hidden = make_item(
            name="Fusible fictif", quantity=Decimal("4.00"),
            min_stock_alert=Decimal("10.00"), condition=ItemCondition.SALVAGED,
            is_active=False,
        )
        cls.bulb = make_item(
            name="Ampoule fictive", inventory=cls.cellar, bin_code="C-1",
            quantity=Decimal("0.00"), min_stock_alert=Decimal("1.00"),
        )
        cls.jar = make_item(
            name="Bocal fictif", inventory=cls.cellar, bin_code="C-2", quantity=Decimal("3.00")
        )
        cls.old_lamp = make_item(
            name="Lampe fictive", inventory=cls.attic, bin_code="G-1",
            quantity=Decimal("5.00"), min_stock_alert=Decimal("10.00"),
            condition=ItemCondition.SALVAGED,
        )

        cls.old = make_movement(cls.screw, days_ago=8)
        cls.recent_screw = make_movement(cls.screw, user=cls.admin_user)
        cls.recent_hidden = make_movement(cls.hidden)
        cls.recent_bulb = make_movement(cls.bulb)
        make_movement(cls.old_lamp)  # inactive inventory: never counted

    def test_every_figure_over_all_inventories(self) -> None:
        dashboard = self.dashboard()
        self.assertEqual(
            [inventory.slug for inventory in dashboard.inventories],
            ["atelier", "bureau", "cave"],
        )
        self.assertEqual(
            self.rows(dashboard),
            [("atelier", 3, 2, 1), ("bureau", 0, 0, 0), ("cave", 2, 1, 1)],
        )
        self.assertEqual(dashboard.in_stock_count, 3)
        self.assertEqual(dashboard.low_stock_count, 2)
        self.assertEqual(dashboard.salvaged_count, 2)
        self.assertEqual(list(dashboard.low_stock_items), [self.bulb, self.resistor])
        self.assertEqual(dashboard.movements_last_7_days, 3)
        self.assertEqual(
            list(dashboard.recent_movements),
            [self.recent_bulb, self.recent_hidden, self.recent_screw, self.old],
        )

    def test_low_stock_items_follow_search_inventory(self) -> None:
        dashboard = self.dashboard()
        self.assertTrue(all(item.is_low_stock for item in dashboard.low_stock_items))

    def test_selected_inventory_limits_every_figure(self) -> None:
        dashboard = self.dashboard(inventory="cave")
        self.assertEqual(dashboard.selected_inventory, self.cellar)
        self.assertEqual(dashboard.selected_slug, "cave")
        self.assertFalse(dashboard.invalid_inventory)
        self.assertEqual(len(dashboard.inventories), 3)  # the selector still lists them all
        self.assertEqual(self.rows(dashboard), [("cave", 2, 1, 1)])
        self.assertEqual(dashboard.in_stock_count, 1)
        self.assertEqual(dashboard.low_stock_count, 1)
        self.assertEqual(dashboard.salvaged_count, 0)
        self.assertEqual(list(dashboard.low_stock_items), [self.bulb])
        self.assertEqual(dashboard.movements_last_7_days, 1)
        self.assertEqual(list(dashboard.recent_movements), [self.recent_bulb])

    def test_selected_empty_inventory(self) -> None:
        dashboard = self.dashboard(inventory="bureau")
        self.assertEqual(self.rows(dashboard), [("bureau", 0, 0, 0)])
        self.assertEqual(dashboard.movements_last_7_days, 0)
        self.assertEqual(dashboard.recent_movements, ())

    def test_all_empty_or_missing_selects_every_inventory(self) -> None:
        for params in ({}, {"inventory": ""}, {"inventory": "all"}):
            with self.subTest(params=params):
                dashboard = self.dashboard(**params)
                self.assertIsNone(dashboard.selected_inventory)
                self.assertFalse(dashboard.invalid_inventory)
                self.assertEqual(len(dashboard.rows), 3)

    def test_unknown_or_inactive_slug_falls_back_to_every_inventory(self) -> None:
        for slug in ("inconnu", "grenier"):
            with self.subTest(slug=slug):
                dashboard = self.dashboard(inventory=slug)
                self.assertIsNone(dashboard.selected_inventory)
                self.assertTrue(dashboard.invalid_inventory)
                self.assertEqual(len(dashboard.rows), 3)
                self.assertEqual(dashboard.in_stock_count, 3)
                self.assertEqual(dashboard.movements_last_7_days, 3)

    def test_old_movement_listed_but_not_counted(self) -> None:
        dashboard = self.dashboard(inventory="atelier")
        self.assertEqual(dashboard.movements_last_7_days, 2)
        self.assertIn(self.old, dashboard.recent_movements)


class RecentMovementsLimitTests(DashboardMixin):
    def test_list_stops_at_fifteen_newest_first(self) -> None:
        item = make_item(quantity=Decimal("1.00"))
        movements = [make_movement(item) for _ in range(17)]
        dashboard = self.dashboard()
        self.assertEqual(list(dashboard.recent_movements), movements[::-1][:15])
        self.assertEqual(dashboard.movements_last_7_days, 17)


class DashboardPermissionTests(DashboardMixin):
    def test_hidden_without_item_permission(self) -> None:
        self.assertEqual(self.context(self.user_with()), {})
        self.assertEqual(self.context(self.user_with("view_stockmovement")), {})

    def test_change_permission_is_enough(self) -> None:
        # Same rule as the sidebar: a user who may change items may see them.
        self.assertIn("inventory_dashboard", self.context(self.user_with("change_inventoryitem")))

    def test_movements_hidden_without_movement_permission(self) -> None:
        item = make_item(quantity=Decimal("3.00"), min_stock_alert=Decimal("5.00"))
        make_movement(item)
        user = self.user_with("view_inventoryitem")
        with CaptureQueriesContext(connection) as queries:
            dashboard = self.dashboard(user)
        self.assertFalse(dashboard.can_view_movements)
        self.assertIsNone(dashboard.movements_last_7_days)
        self.assertEqual(dashboard.recent_movements, ())
        self.assertFalse(
            any("inventory_stockmovement" in query["sql"] for query in queries.captured_queries)
        )
        # The rest is unchanged.
        self.assertEqual(dashboard.in_stock_count, 1)
        self.assertEqual(list(dashboard.low_stock_items), [item])

    def test_movements_shown_with_movement_permission(self) -> None:
        make_movement(make_item(quantity=Decimal("1.00")))
        dashboard = self.dashboard(self.user_with("view_inventoryitem", "view_stockmovement"))
        self.assertTrue(dashboard.can_view_movements)
        self.assertEqual(dashboard.movements_last_7_days, 1)


class DashboardQueryCountTests(DashboardMixin):
    def _count_queries(self) -> int:
        """Build the dashboard and read every related object a template would show."""
        with CaptureQueriesContext(connection) as queries:
            dashboard = self.dashboard()
            for row in dashboard.rows:
                str(row.inventory)
            for item in dashboard.low_stock_items:
                item.full_location, str(item.category)
            for movement in dashboard.recent_movements:
                movement.item.full_location, str(movement.performed_by)
        return len(queries.captured_queries)

    def _populate(self, index: int) -> None:
        inventory = make_inventory(f"Inventaire fictif {index}", f"inventaire-{index}")
        for number in range(3):
            item = make_item(
                name=f"Article fictif {index}-{number}", inventory=inventory,
                bin_code=f"A-{number + 1}", quantity=Decimal("1.00"),
                min_stock_alert=Decimal("2.00"),
            )
            make_movement(item, user=self.admin_user)

    def test_query_count_does_not_grow(self) -> None:
        self._populate(1)
        small = self._count_queries()
        for index in range(2, 6):
            self._populate(index)
        self.assertEqual(self._count_queries(), small)
