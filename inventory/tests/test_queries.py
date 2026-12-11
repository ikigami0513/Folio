"""Item search: each filter alone, combined, and what is always left out."""
from decimal import Decimal

from django.test import TestCase

from inventory.models import InventoryItem, ItemCondition
from inventory.services.queries import search_inventory
from inventory.tests.factories import make_category, make_inventory, make_item


class SearchAssertions(TestCase):
    """Shared helpers; holds no test of its own."""

    def assertFinds(self, expected: list[InventoryItem], **filters: object) -> None:
        """Compare the results with the expected items, order included."""
        self.assertEqual(list(search_inventory(**filters)), expected)

    def assertFindsBins(self, expected: list[str], bin_prefix: str) -> None:
        """Compare the bin codes found by a prefix, in any order."""
        found = [item.bin_code for item in search_inventory(bin_prefix=bin_prefix)]
        self.assertCountEqual(found, expected)


class SearchScopeTests(SearchAssertions):
    def test_without_argument_lists_active_inventories_sorted(self) -> None:
        screw = make_item(name="Vis fictive")
        second_bolt = make_item(name="Boulon fictif", inventory=make_inventory("Cave", "cave"))
        third_bolt = make_item(name="Boulon fictif")
        self.assertFinds([second_bolt, third_bolt, screw])

    def test_empty_database(self) -> None:
        self.assertFinds([])

    def test_inactive_item_is_never_returned(self) -> None:
        make_item(is_active=False)
        self.assertFinds([])
        self.assertFinds([], query="vis", inventory_slug="atelier", bin_prefix="A")

    def test_inactive_inventory_is_never_returned_even_when_targeted(self) -> None:
        make_item()
        inventory = make_inventory()
        inventory.is_active = False
        inventory.save()
        self.assertFinds([])
        self.assertFinds([], inventory_slug="atelier")

    def test_inactive_category_hides_nothing(self) -> None:
        item = make_item()
        category = make_category()
        category.is_active = False
        category.save()
        self.assertFinds([item])
        self.assertFinds([item], category_slug="visserie")

    def test_result_needs_a_single_query(self) -> None:
        make_item()
        make_item(
            inventory=make_inventory("Cave", "cave"),
            category=make_category("Outillage", "outillage"),
        )
        with self.assertNumQueries(1):
            for item in search_inventory():
                str(item.inventory)
                str(item.category)


class SearchTextTests(SearchAssertions):
    def test_query_looks_in_each_field_ignoring_case(self) -> None:
        by_name = make_item(name="Tournevis fictif", bin_code="B-1")
        by_reference = make_item(name="Article 1", reference="REF-XYZ", bin_code="B-2")
        by_bin = make_item(name="Article 2", bin_code="Q-9")
        by_specs = make_item(name="Article 3", specs="Acier inox", bin_code="B-3")
        for query, expected in [
            ("tourneVIS", by_name),
            ("f-xy", by_reference),
            ("q-9", by_bin),
            ("INOX", by_specs),
        ]:
            with self.subTest(query=query):
                self.assertFinds([expected], query=query)

    def test_query_spaces(self) -> None:
        item = make_item()
        self.assertFinds([item], query="   ")
        self.assertFinds([item], query="  m3x10 ")

    def test_query_wildcards_are_literal(self) -> None:
        make_item()
        self.assertFinds([], query="%")
        self.assertFinds([], query="_")

    def test_query_without_match(self) -> None:
        make_item()
        self.assertFinds([], query="introuvable")


class SearchFilterTests(SearchAssertions):
    def test_inventory(self) -> None:
        make_item()
        in_cellar = make_item(inventory=make_inventory("Cave", "cave"))
        self.assertFinds([in_cellar], inventory_slug="cave")

    def test_category(self) -> None:
        make_item()
        tool = make_item(category=make_category("Outillage", "outillage"))
        self.assertFinds([tool], category_slug="outillage")

    def test_condition(self) -> None:
        make_item()
        salvaged = make_item(condition=ItemCondition.SALVAGED)
        self.assertFinds([salvaged], condition=ItemCondition.SALVAGED)

    def test_unknown_values_find_nothing(self) -> None:
        make_item()
        for name in ["inventory_slug", "category_slug", "condition"]:
            with self.subTest(filter=name):
                self.assertFinds([], **{name: "inconnu"})

    def test_filters_add_up(self) -> None:
        cellar = make_inventory("Cave", "cave")
        tools = make_category("Outillage", "outillage")
        fields: dict[str, object] = {
            "name": "Pince fictive",
            "inventory": cellar,
            "category": tools,
            "bin_code": "C-1-1",
            "condition": ItemCondition.USED,
            "quantity": Decimal("1.00"),
            "min_stock_alert": Decimal("2.00"),
        }
        wanted = make_item(**fields)
        # Each of these misses exactly one filter.
        for different in [
            {"name": "Marteau fictif"},
            {"inventory": make_inventory()},
            {"category": make_category()},
            {"bin_code": "C-2-1"},
            {"condition": ItemCondition.NEW},
            {"quantity": Decimal("0.00")},
            {"min_stock_alert": Decimal("0.00")},
        ]:
            make_item(**{**fields, **different})
        self.assertFinds(
            [wanted],
            query="pince",
            inventory_slug="cave",
            category_slug="outillage",
            bin_prefix="c-1",
            condition=ItemCondition.USED,
            in_stock_only=True,
            low_stock_only=True,
        )


class SearchBinPrefixTests(SearchAssertions):
    BINS = ["A-4", "A-4-2", "A-40-1", "AB-1"]

    def setUp(self) -> None:
        for code in self.BINS:
            make_item(bin_code=code)

    def test_whole_segments_only(self) -> None:
        for prefix in ["a-4", "A-4-", " A-4 ", "A-4--"]:
            with self.subTest(prefix=prefix):
                self.assertFindsBins(["A-4", "A-4-2"], prefix)

    def test_single_segment(self) -> None:
        self.assertFindsBins(["A-4", "A-4-2", "A-40-1"], "A")

    def test_full_code(self) -> None:
        self.assertFindsBins(["A-4-2"], "a-4-2")

    def test_empty_once_cleaned_does_not_filter(self) -> None:
        for prefix in ["", "-", " - ", "   "]:
            with self.subTest(prefix=prefix):
                self.assertFindsBins(self.BINS, prefix)


class SearchStockTests(SearchAssertions):
    def test_in_stock_only(self) -> None:
        make_item(quantity=Decimal("0.00"))
        in_stock = make_item(quantity=Decimal("0.01"))
        self.assertFinds([in_stock], in_stock_only=True)

    def test_low_stock_matches_the_model_property(self) -> None:
        for quantity, threshold in [
            ("0.00", "0.00"),  # not watched
            ("5.00", "0.00"),  # not watched
            ("0.00", "5.00"),  # low
            ("4.99", "5.00"),  # low
            ("5.00", "5.00"),  # low: threshold reached
            ("5.01", "5.00"),
            ("10.00", "9.00"),  # would be low if compared as text
        ]:
            make_item(quantity=Decimal(quantity), min_stock_alert=Decimal(threshold))
        expected = [item for item in InventoryItem.objects.order_by("pk") if item.is_low_stock]
        self.assertEqual(len(expected), 3)
        self.assertFinds(expected, low_stock_only=True)
