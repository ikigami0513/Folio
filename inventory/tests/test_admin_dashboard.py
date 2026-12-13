"""Dashboard page through the test client: Finances / Inventory tabs and the Inventory section.

The figures themselves are tested on the context (``test_dashboard.py``); here,
what the page renders, which tab is shown, and where the "Stock bas" links lead.
"""
import html
import re
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser, Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from inventory.models import Inventory, ItemCondition
from inventory.tests.factories import make_inventory, make_item
from inventory.tests.test_dashboard import make_movement

INDEX_URL = reverse("admin:index")
INVENTORY_TEMPLATE = "inventory/dashboard.html"
BUDGET_TEMPLATE = "budget/dashboard.html"
ITEMS_URL = reverse("admin:inventory_inventoryitem_changelist")
FINANCES_ONLY_TEXT = "Charges fixes de la période"
INVENTORY_ONLY_TEXT = "Répartition par inventaire"
LOW_STOCK_LINK = re.compile(r'href="(' + re.escape(ITEMS_URL) + r'\?low_stock=yes[^"]*)"')
User = get_user_model()


class AdminDashboardMixin(TestCase):
    """Shared helpers; holds no ``test_*`` method."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin-fictif", password="mot-de-passe-fictif"
        )

    def user_with(self, *codenames: str) -> AbstractUser:
        username = f"lecteur-fictif-{User.objects.count()}"
        user = User.objects.create_user(username=username, is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        return user

    def page(self, user: AbstractUser | None = None, **params: str):
        self.client.force_login(user or self.admin_user)
        response = self.client.get(INDEX_URL, params)
        self.assertEqual(response.status_code, 200)
        return response

    def tabs(self, response) -> list[tuple[str, bool]]:
        return [(tab["title"], tab["active"]) for tab in response.context["tabs_list"]]

    def low_stock_links(self, response) -> list[str]:
        """Every "Stock bas" link of the page, unescaped as a browser would follow it."""
        return [html.unescape(link) for link in LOW_STOCK_LINK.findall(response.content.decode())]

    def listed_items(self, link: str) -> list:
        """Items shown by the admin list a link opens (as the superuser)."""
        self.client.force_login(self.admin_user)
        response = self.client.get(link)
        self.assertEqual(response.status_code, 200)
        return list(response.context["cl"].result_list)


class DashboardTabsTests(AdminDashboardMixin):
    def test_superuser_sees_every_tab_finances_first(self) -> None:
        response = self.page()
        self.assertEqual(
            self.tabs(response), [("Finances", True), ("Inventaire", False), ("Projets", False)]
        )
        self.assertEqual(response.context["active_tab"], "finances")
        self.assertTemplateUsed(response, BUDGET_TEMPLATE)
        self.assertTemplateNotUsed(response, INVENTORY_TEMPLATE)
        self.assertContains(response, FINANCES_ONLY_TEXT)
        self.assertNotContains(response, INVENTORY_ONLY_TEXT)

    def test_inventory_tab(self) -> None:
        response = self.page(tab="inventory")
        self.assertEqual(
            self.tabs(response), [("Finances", False), ("Inventaire", True), ("Projets", False)]
        )
        self.assertTemplateUsed(response, INVENTORY_TEMPLATE)
        self.assertTemplateNotUsed(response, BUDGET_TEMPLATE)
        self.assertContains(response, INVENTORY_ONLY_TEXT)
        self.assertNotContains(response, FINANCES_ONLY_TEXT)

    def test_unknown_tab_falls_back_to_first(self) -> None:
        for tab in ("inconnu", ""):
            with self.subTest(tab=tab):
                response = self.page(tab=tab)
                self.assertEqual(response.context["active_tab"], "finances")
                self.assertContains(response, FINANCES_ONLY_TEXT)

    def test_inventory_only_user(self) -> None:
        user = self.user_with("view_inventoryitem")
        response = self.page(user)
        self.assertEqual(self.tabs(response), [("Inventaire", True)])
        self.assertContains(response, INVENTORY_ONLY_TEXT)

    def test_tab_without_permission_falls_back_to_first_available(self) -> None:
        response = self.page(self.user_with("view_inventoryitem"), tab="finances")
        self.assertEqual(response.context["active_tab"], "inventory")
        self.assertNotContains(response, FINANCES_ONLY_TEXT)
        self.assertContains(response, INVENTORY_ONLY_TEXT)

    def test_no_part_shows_unfold_default_dashboard(self) -> None:
        response = self.page(self.user_with())
        self.assertNotIn("tabs_list", response.context)
        self.assertTemplateUsed(response, "unfold/helpers/dashboard_default.html")
        self.assertTemplateNotUsed(response, INVENTORY_TEMPLATE)
        self.assertTemplateNotUsed(response, BUDGET_TEMPLATE)

    def test_tab_links_keep_the_other_parameters(self) -> None:
        response = self.page(period="2026-11", inventory="atelier", tab="inventory")
        links = {tab["title"]: tab["link"] for tab in response.context["tabs_list"]}
        for title, tab in (
            ("Finances", "finances"), ("Inventaire", "inventory"), ("Projets", "projects")
        ):
            with self.subTest(tab=tab):
                self.assertEqual(
                    parse_qs(urlsplit(links[title]).query),
                    {"period": ["2026-11"], "inventory": ["atelier"], "tab": [tab]},
                )
        # Escaped in the HTML.
        self.assertContains(response, "period=2026-11&amp;inventory=atelier&amp;tab=finances")

    def test_inventory_selector_keeps_the_tab(self) -> None:
        response = self.page(tab="inventory")
        self.assertContains(response, '<input type="hidden" name="tab" value="inventory">', html=True)


class InventoryDataMixin(AdminDashboardMixin):
    """Fictitious inventories shared by the section and link tests; no ``test_*`` method."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.workshop = make_inventory("Atelier", "atelier")
        cls.cellar = make_inventory("Cave", "cave")
        cls.attic = make_inventory("Grenier", "grenier")
        Inventory.objects.filter(pk=cls.attic.pk).update(is_active=False)

        cls.screw = make_item(name="Vis fictive", quantity=Decimal("10.00"), unit="pièce")
        cls.resistor = make_item(
            name="Résistance fictive", bin_code="A-1", quantity=Decimal("2.50"), unit="m",
            min_stock_alert=Decimal("5.00"), condition=ItemCondition.SALVAGED,
        )
        cls.hidden = make_item(
            name="Fusible inactif fictif", bin_code="A-2", quantity=Decimal("1.00"),
            min_stock_alert=Decimal("10.00"), is_active=False,
        )
        cls.bulb = make_item(
            name="Ampoule fictive", inventory=cls.cellar, bin_code="C-1",
            quantity=Decimal("0.00"), min_stock_alert=Decimal("1.00"),
        )
        cls.old_lamp = make_item(
            name="Lampe du grenier fictive", inventory=cls.attic, bin_code="G-1",
            quantity=Decimal("1.00"), min_stock_alert=Decimal("10.00"),
        )
        cls.movement = make_movement(cls.screw, user=cls.admin_user)


class InventorySectionTests(InventoryDataMixin):
    def test_figures_breakdown_low_stock_and_movements(self) -> None:
        response = self.page(tab="inventory")
        self.assertContains(response, "Inventaire : tous les inventaires")
        for text in (
            "Références en stock",
            "Alertes stock bas",
            "Articles de récupération",
            "Mouvements 7 derniers jours",
            "Derniers mouvements de stock",
            "Atelier / A-1",  # location of a low stock item
            "2,50 m",  # quantity with its unit
            "5 m",  # threshold with its unit
            "+1 pièce",  # movement delta with its unit
            "Réapprovisionnement",
            str(self.admin_user),
            reverse("admin:inventory_inventoryitem_change", args=[self.resistor.pk]),
            reverse("admin:inventory_inventoryitem_change", args=[self.bulb.pk]),
            reverse("admin:inventory_inventoryitem_change", args=[self.screw.pk]),
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)
        dashboard = response.context["inventory_dashboard"]
        self.assertEqual(
            [(row.inventory.slug, row.item_count, row.in_stock_count, row.low_stock_count)
             for row in dashboard.rows],
            [("atelier", 2, 2, 1), ("cave", 1, 0, 1)],
        )
        # Inactive item and inactive inventory never shown.
        self.assertNotContains(response, "Fusible inactif fictif")
        self.assertNotContains(response, "Lampe du grenier fictive")
        self.assertNotContains(response, "Grenier")

    def test_selected_inventory_limits_the_page(self) -> None:
        response = self.page(tab="inventory", inventory="cave")
        self.assertContains(response, "Inventaire : Cave")
        self.assertContains(response, '<option value="cave" selected>Cave</option>', html=True)
        self.assertContains(response, "Ampoule fictive")
        self.assertNotContains(response, "Résistance fictive")
        self.assertNotContains(response, "Vis fictive")  # nor its movement
        self.assertNotContains(response, "Inventaire inconnu ou inactif")

    def test_unknown_or_inactive_inventory_is_reported(self) -> None:
        for slug in ("inconnu", "grenier"):
            with self.subTest(slug=slug):
                response = self.page(tab="inventory", inventory=slug)
                self.assertContains(response, "Inventaire inconnu ou inactif")
                self.assertContains(response, '<option value="all" selected>Tous</option>', html=True)
                self.assertContains(response, "Résistance fictive")

    def test_movements_hidden_without_movement_permission(self) -> None:
        response = self.page(self.user_with("view_inventoryitem"), tab="inventory")
        self.assertContains(response, "Alertes stock bas")
        self.assertNotContains(response, "Mouvements 7 derniers jours")
        self.assertNotContains(response, "Derniers mouvements de stock")
        self.assertNotContains(response, "Réapprovisionnement")

    def test_movements_shown_with_movement_permission(self) -> None:
        user = self.user_with("view_inventoryitem", "view_stockmovement")
        response = self.page(user, tab="inventory")
        self.assertContains(response, "Mouvements 7 derniers jours")
        self.assertContains(response, "Derniers mouvements de stock")


class LowStockLinksTests(InventoryDataMixin):
    def test_breakdown_links_open_exactly_the_alerts_of_each_inventory(self) -> None:
        response = self.page(tab="inventory")
        links = self.low_stock_links(response)
        self.assertEqual(len(links), 2)  # one per breakdown line, none on the card
        alerts = response.context["inventory_dashboard"].low_stock_items
        for inventory, link in zip((self.workshop, self.cellar), links, strict=True):
            with self.subTest(inventory=inventory.slug):
                self.assertEqual(
                    parse_qs(urlsplit(link).query),
                    {"low_stock": ["yes"], "is_active__exact": ["1"],
                     "inventory__id__exact": [str(inventory.pk)]},
                )
                expected = [item for item in alerts if item.inventory_id == inventory.pk]
                self.assertCountEqual(self.listed_items(link), expected)
        # The inactive item of the workshop is not listed.
        self.assertNotIn(self.hidden, self.listed_items(links[0]))

    def test_card_link_of_a_selected_inventory(self) -> None:
        response = self.page(tab="inventory", inventory="atelier")
        links = self.low_stock_links(response)
        self.assertEqual(len(links), 2)  # the card and the single breakdown line
        self.assertEqual(links[0], links[1])
        self.assertEqual(self.listed_items(links[0]), [self.resistor])
        self.assertEqual(
            list(response.context["inventory_dashboard"].low_stock_items), [self.resistor]
        )

    def test_no_card_link_with_every_inventory(self) -> None:
        response = self.page(tab="inventory")
        self.assertNotContains(response, "Voir les articles en stock bas")

    def test_no_link_on_a_zero_count(self) -> None:
        response = self.page(tab="inventory", inventory="atelier")
        self.assertEqual(len(self.low_stock_links(response)), 2)
        empty = make_inventory("Bureau", "bureau")
        response = self.page(tab="inventory", inventory=empty.slug)
        self.assertEqual(self.low_stock_links(response), [])


class DashboardPageQueryCountTests(AdminDashboardMixin):
    def _populate(self, index: int) -> None:
        inventory = make_inventory(f"Inventaire fictif {index}", f"inventaire-{index}")
        for number in range(3):
            item = make_item(
                name=f"Article fictif {index}-{number}", inventory=inventory,
                bin_code=f"A-{number + 1}", quantity=Decimal("1.00"),
                min_stock_alert=Decimal("2.00"),
            )
            make_movement(item, user=self.admin_user)

    def _count_queries(self) -> int:
        self.client.force_login(self.admin_user)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(INDEX_URL, {"tab": "inventory"})
        self.assertEqual(response.status_code, 200)
        return len(queries.captured_queries)

    def test_query_count_does_not_grow(self) -> None:
        self._populate(1)
        self._count_queries()  # warm-up: caches filled on the first request
        small = self._count_queries()
        for index in range(2, 6):
            self._populate(index)
        self.assertEqual(self._count_queries(), small)
