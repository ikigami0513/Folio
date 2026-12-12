"""Supplies: model, ``create_supply()``, stock withdrawal, line prices and totals."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from inventory.models import MovementReason, StockMovement
from inventory.services.stock import InsufficientStockError
from projects.models import (
    QUANTITY_NOT_POSITIVE_MESSAGE,
    TASK_OTHER_PROJECT_MESSAGE,
    UNIT_PRICE_NEGATIVE_MESSAGE,
    SupplyItem,
    SupplyStatus,
)
from projects.services.supplies import (
    SUPPLY_ALREADY_TAKEN_MESSAGE,
    SUPPLY_NOT_FOUND_MESSAGE,
    SUPPLY_WITHOUT_ITEM_MESSAGE,
    TAKEN_FROM_STOCK_RESERVED_MESSAGE,
    SupplyTotals,
    consume_supply_from_inventory,
    create_supply,
    effective_unit_price,
    line_total,
    project_supply_totals,
)
from projects.tests.factories import (
    make_inventory_item,
    make_project,
    make_supply,
    make_task,
    make_user,
)


class AmountAssertions:
    """Compare amounts by value and by text (``0.00``, not ``0``); no ``test_*``."""

    def assertAmount(self, actual: Decimal | None, expected: str) -> None:
        self.assertIsInstance(actual, Decimal)  # type: ignore[attr-defined]
        self.assertEqual(str(actual), expected)  # type: ignore[attr-defined]


class SupplyItemModelTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.other_project = make_project(name="Autre projet", slug="autre-projet")

    def build_supply(self, **overrides: object) -> SupplyItem:
        fields: dict[str, object] = {"project": self.project, "name": "Câble fictif"}
        fields.update(overrides)
        return SupplyItem(**fields)

    def test_defaults_str_and_ordering(self) -> None:
        first = make_supply(self.project)
        second = make_supply(self.project, name="Autre fourniture")
        first.refresh_from_db()
        self.assertEqual(str(first.quantity), "1.00")
        self.assertEqual(first.status, SupplyStatus.TO_BUY)
        self.assertIsNone(first.task)
        self.assertIsNone(first.inventory_item)
        self.assertIsNone(first.estimated_unit_price)
        self.assertIsNone(first.actual_unit_price)
        self.assertEqual(first.unit, "")
        self.assertEqual(first.supplier_name, "")
        self.assertEqual(first.supplier_url, "")
        self.assertEqual(first.notes, "")
        self.assertIsNotNone(first.created_at)
        self.assertEqual(str(first), "Câble fictif")
        self.assertEqual(list(SupplyItem.objects.all()), [first, second])
        self.assertEqual(list(self.project.supplies.all()), [first, second])

    def test_status_labels(self) -> None:
        self.assertEqual(
            [str(label) for label in SupplyStatus.labels],
            ["À acheter", "Commandé", "Reçu", "Pris dans le stock"],
        )

    def test_cascade_from_project(self) -> None:
        make_supply(self.project)
        self.project.delete()
        self.assertFalse(SupplyItem.objects.exists())

    def test_task_deletion_keeps_supply(self) -> None:
        task = make_task(self.project)
        supply = make_supply(self.project, task=task)
        self.assertEqual(list(task.supplies.all()), [supply])
        task.delete()
        supply.refresh_from_db()
        self.assertIsNone(supply.task)

    def test_inventory_item_deletion_keeps_supply(self) -> None:
        item = make_inventory_item()
        supply = make_supply(self.project, inventory_item=item)
        self.assertEqual(list(item.project_supplies.all()), [supply])
        item.delete()
        supply.refresh_from_db()
        self.assertIsNone(supply.inventory_item)

    def test_invalid_amounts_refused_by_full_clean(self) -> None:
        cases = [
            ("quantity", Decimal("0.00"), QUANTITY_NOT_POSITIVE_MESSAGE),
            ("quantity", Decimal("-1.00"), QUANTITY_NOT_POSITIVE_MESSAGE),
            ("estimated_unit_price", Decimal("-0.01"), UNIT_PRICE_NEGATIVE_MESSAGE),
            ("actual_unit_price", Decimal("-0.01"), UNIT_PRICE_NEGATIVE_MESSAGE),
        ]
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                supply = self.build_supply(**{field: value})
                with self.assertRaises(ValidationError) as caught:
                    supply.full_clean()
                self.assertEqual(caught.exception.message_dict[field], [message])

    def test_valid_amounts_accepted(self) -> None:
        cases = [
            {"quantity": Decimal("0.01")},
            {"estimated_unit_price": None, "actual_unit_price": None},
            {"estimated_unit_price": Decimal("0.00"), "actual_unit_price": Decimal("0.00")},
        ]
        for fields in cases:
            with self.subTest(fields=fields):
                self.build_supply(**fields).full_clean()

    def test_invalid_amounts_refused_by_database(self) -> None:
        supply = make_supply(self.project)
        cases = [
            ("quantity", Decimal("0.00")),
            ("quantity", Decimal("-1.00")),
            ("estimated_unit_price", Decimal("-0.01")),
            ("actual_unit_price", Decimal("-0.01")),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    SupplyItem.objects.filter(pk=supply.pk).update(**{field: value})

    def test_clean_refuses_task_of_other_project(self) -> None:
        task = make_task(self.other_project)
        with self.assertRaises(ValidationError) as caught:
            self.build_supply(task=task).full_clean()
        self.assertEqual(
            caught.exception.message_dict["task"], [TASK_OTHER_PROJECT_MESSAGE]
        )

    def test_clean_accepts_task_of_project_and_empty_task(self) -> None:
        task = make_task(self.project)
        for value in (task, None):
            with self.subTest(task=value):
                self.build_supply(task=value).full_clean()

    def test_clean_without_project_does_not_crash(self) -> None:
        task = make_task(self.project)
        supply = SupplyItem(name="Câble fictif", task=task)
        supply.clean()
        with self.assertRaises(ValidationError) as caught:
            supply.full_clean()
        self.assertIn("project", caught.exception.message_dict)
        self.assertNotIn("task", caught.exception.message_dict)


class CreateSupplyTests(TestCase):
    def setUp(self) -> None:
        self.project = make_project()
        self.other_project = make_project(name="Autre projet", slug="autre-projet")

    def test_creates_with_given_fields(self) -> None:
        supply = create_supply(
            project=self.project,
            name="Gaine fictive",
            quantity=Decimal("2.50"),
            estimated_unit_price=Decimal("3.20"),
        )
        supply.refresh_from_db()
        self.assertEqual(supply.project, self.project)
        self.assertEqual(supply.name, "Gaine fictive")
        self.assertEqual(str(supply.quantity), "2.50")

    def test_project_deduced_from_task(self) -> None:
        task = make_task(self.project)
        for fields in ({}, {"project": None}):
            with self.subTest(fields=fields):
                supply = create_supply(task=task, name="Câble fictif", **fields)
                self.assertEqual(supply.project, self.project)
                self.assertEqual(supply.task, task)

    def test_name_copied_from_inventory_item(self) -> None:
        item = make_inventory_item("Vis M4 fictive")
        for fields in ({}, {"name": ""}):
            with self.subTest(fields=fields):
                supply = create_supply(project=self.project, inventory_item=item, **fields)
                supply.refresh_from_db()
                self.assertEqual(supply.name, "Vis M4 fictive")

    def test_given_values_are_kept(self) -> None:
        task = make_task(self.project)
        item = make_inventory_item("Vis M4 fictive")
        supply = create_supply(
            project=self.project, task=task, inventory_item=item, name="Mon nom"
        )
        self.assertEqual(supply.name, "Mon nom")
        self.assertEqual(supply.project, self.project)

    def test_contradicting_project_refused(self) -> None:
        task = make_task(self.project)
        with self.assertRaises(ValidationError) as caught:
            create_supply(project=self.other_project, task=task, name="Câble fictif")
        self.assertEqual(
            caught.exception.message_dict["task"], [TASK_OTHER_PROJECT_MESSAGE]
        )
        self.assertFalse(SupplyItem.objects.exists())

    def test_invalid_supply_writes_nothing(self) -> None:
        cases = [
            {"project": self.project, "name": "x", "quantity": Decimal("0.00")},
            {"project": self.project, "name": ""},
            {"name": "Sans projet"},
        ]
        for fields in cases:
            with self.subTest(fields=fields):
                with self.assertRaises(ValidationError):
                    create_supply(**fields)
                self.assertFalse(SupplyItem.objects.exists())

    def test_taken_from_stock_status_refused(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            create_supply(
                project=self.project,
                name="Câble fictif",
                status=SupplyStatus.TAKEN_FROM_STOCK,
            )
        self.assertEqual(
            caught.exception.message_dict["status"], [TAKEN_FROM_STOCK_RESERVED_MESSAGE]
        )
        self.assertFalse(SupplyItem.objects.exists())

    def test_other_statuses_accepted(self) -> None:
        for status in (SupplyStatus.TO_BUY, SupplyStatus.ORDERED, SupplyStatus.RECEIVED):
            with self.subTest(status=status):
                supply = create_supply(project=self.project, name="Câble fictif", status=status)
                supply.refresh_from_db()
                self.assertEqual(supply.status, status)


class ConsumeSupplyFromInventoryTests(TestCase):
    def setUp(self) -> None:
        self.user = make_user()
        self.project = make_project(name="Serveur fictif")
        self.item = make_inventory_item(quantity=Decimal("10.00"))

    def supply(self, **overrides: object) -> SupplyItem:
        fields: dict[str, object] = {
            "inventory_item": self.item,
            "quantity": Decimal("3.00"),
        }
        fields.update(overrides)
        return make_supply(self.project, **fields)

    def project_movements(self) -> list[StockMovement]:
        return list(StockMovement.objects.filter(reason=MovementReason.PROJECT_USE))

    def assertNothingWritten(self, supply: SupplyItem, status: str) -> None:
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "10.00")
        self.assertEqual(self.project_movements(), [])
        supply.refresh_from_db()
        self.assertEqual(supply.status, status)

    def test_withdraws_stock_and_marks_supply(self) -> None:
        supply = self.supply()
        returned = consume_supply_from_inventory(supply.pk, self.user)
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "7.00")
        [movement] = self.project_movements()
        self.assertEqual(movement.item, self.item)
        self.assertEqual(str(movement.delta), "-3.00")
        self.assertEqual(str(movement.quantity_after), "7.00")
        self.assertEqual(movement.performed_by, self.user)
        self.assertEqual(movement.reference_note, "Projet : Serveur fictif")
        self.assertEqual(returned.status, SupplyStatus.TAKEN_FROM_STOCK)
        supply.refresh_from_db()
        self.assertEqual(supply.status, SupplyStatus.TAKEN_FROM_STOCK)

    def test_decimal_quantity_withdrawn_exactly(self) -> None:
        supply = self.supply(quantity=Decimal("0.50"))
        consume_supply_from_inventory(supply.pk, self.user)
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "9.50")
        [movement] = self.project_movements()
        self.assertEqual(str(movement.delta), "-0.50")

    def test_stock_brought_exactly_to_zero(self) -> None:
        supply = self.supply(quantity=Decimal("10.00"))
        consume_supply_from_inventory(supply.pk, self.user)
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "0.00")

    def test_insufficient_stock_writes_nothing(self) -> None:
        supply = self.supply(quantity=Decimal("10.01"))
        with self.assertRaises(InsufficientStockError):
            consume_supply_from_inventory(supply.pk, self.user)
        self.assertNothingWritten(supply, SupplyStatus.TO_BUY)

    def test_supply_without_item_refused(self) -> None:
        supply = self.supply(inventory_item=None)
        with self.assertRaises(ValidationError) as caught:
            consume_supply_from_inventory(supply.pk, self.user)
        self.assertEqual(caught.exception.messages, [SUPPLY_WITHOUT_ITEM_MESSAGE])
        self.assertNothingWritten(supply, SupplyStatus.TO_BUY)

    def test_already_taken_refused(self) -> None:
        supply = self.supply(status=SupplyStatus.TAKEN_FROM_STOCK)
        with self.assertRaises(ValidationError) as caught:
            consume_supply_from_inventory(supply.pk, self.user)
        self.assertEqual(caught.exception.messages, [SUPPLY_ALREADY_TAKEN_MESSAGE])
        self.assertNothingWritten(supply, SupplyStatus.TAKEN_FROM_STOCK)

    def test_second_withdrawal_refused(self) -> None:
        supply = self.supply()
        consume_supply_from_inventory(supply.pk, self.user)
        with self.assertRaises(ValidationError) as caught:
            consume_supply_from_inventory(supply.pk, self.user)
        self.assertEqual(caught.exception.messages, [SUPPLY_ALREADY_TAKEN_MESSAGE])
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "7.00")
        self.assertEqual(len(self.project_movements()), 1)

    def test_unknown_supply_refused(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            consume_supply_from_inventory(999_999, self.user)
        self.assertEqual(caught.exception.messages, [SUPPLY_NOT_FOUND_MESSAGE])
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "10.00")
        self.assertEqual(self.project_movements(), [])

    def test_stale_instance_checked_against_database(self) -> None:
        supply = self.supply()
        stale = SupplyItem.objects.get(pk=supply.pk)
        SupplyItem.objects.filter(pk=supply.pk).update(status=SupplyStatus.TAKEN_FROM_STOCK)
        self.assertEqual(stale.status, SupplyStatus.TO_BUY)
        with self.assertRaises(ValidationError) as caught:
            consume_supply_from_inventory(stale.pk, self.user)
        self.assertEqual(caught.exception.messages, [SUPPLY_ALREADY_TAKEN_MESSAGE])
        self.assertNothingWritten(supply, SupplyStatus.TAKEN_FROM_STOCK)

    def test_quantity_read_from_database(self) -> None:
        supply = self.supply()
        SupplyItem.objects.filter(pk=supply.pk).update(quantity=Decimal("4.00"))
        consume_supply_from_inventory(supply.pk, self.user)
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "6.00")

    def test_inactive_item_withdrawn(self) -> None:
        self.item = make_inventory_item(
            "Vis inactive fictive", quantity=Decimal("10.00"), is_active=False
        )
        supply = self.supply()
        consume_supply_from_inventory(supply.pk, self.user)
        self.item.refresh_from_db()
        self.assertEqual(str(self.item.quantity), "7.00")
        supply.refresh_from_db()
        self.assertEqual(supply.status, SupplyStatus.TAKEN_FROM_STOCK)

    def test_without_user(self) -> None:
        supply = self.supply()
        consume_supply_from_inventory(supply.pk, None)
        [movement] = self.project_movements()
        self.assertIsNone(movement.performed_by)


class LinePriceTests(AmountAssertions, TestCase):
    def setUp(self) -> None:
        self.project = make_project()

    def test_effective_unit_price(self) -> None:
        cases = [
            (Decimal("4.00"), Decimal("5.00"), "5.00"),
            (Decimal("4.00"), None, "4.00"),
            (None, Decimal("0.00"), "0.00"),
            (None, None, "0.00"),
        ]
        for estimated, actual, expected in cases:
            with self.subTest(estimated=estimated, actual=actual):
                supply = SupplyItem(
                    estimated_unit_price=estimated, actual_unit_price=actual
                )
                self.assertAmount(effective_unit_price(supply), expected)

    def test_line_total_rounded_half_up(self) -> None:
        cases = [
            (Decimal("3.00"), Decimal("2.50"), "7.50"),
            # 0.25 x 0.10 = 0.025: half up gives 0.03 (banker's rounding 0.02).
            (Decimal("0.25"), Decimal("0.10"), "0.03"),
            (Decimal("1.50"), Decimal("0.33"), "0.50"),
        ]
        for quantity, price, expected in cases:
            with self.subTest(quantity=quantity, price=price):
                supply = SupplyItem(quantity=quantity, estimated_unit_price=price)
                self.assertAmount(line_total(supply), expected)

    def test_line_total_without_price(self) -> None:
        supply = make_supply(
            self.project, quantity=Decimal("3.00"), status=SupplyStatus.TAKEN_FROM_STOCK
        )
        supply.refresh_from_db()
        self.assertAmount(line_total(supply), "0.00")


class ProjectSupplyTotalsTests(AmountAssertions, TestCase):
    def setUp(self) -> None:
        self.project = make_project(budget_limit=Decimal("100.00"))

    def add(self, status: str, price: str, quantity: str = "1.00") -> None:
        make_supply(
            self.project,
            status=status,
            quantity=Decimal(quantity),
            estimated_unit_price=Decimal(price),
        )

    def totals(self) -> SupplyTotals:
        self.project.refresh_from_db()
        return project_supply_totals(self.project)

    def test_empty_project(self) -> None:
        totals = self.totals()
        for value in (
            totals.total_to_buy,
            totals.total_ordered,
            totals.total_acquired,
            totals.grand_total,
        ):
            self.assertAmount(value, "0.00")
        self.assertAmount(totals.budget_remaining, "100.00")
        self.assertIs(totals.is_over_budget, False)

    def test_totals_by_status(self) -> None:
        self.add(SupplyStatus.TO_BUY, "10.00", quantity="2.00")
        self.add(SupplyStatus.TO_BUY, "1.25")
        self.add(SupplyStatus.ORDERED, "7.10")
        self.add(SupplyStatus.RECEIVED, "5.00")
        self.add(SupplyStatus.TAKEN_FROM_STOCK, "3.30", quantity="0.50")
        # Actual price wins over the estimated one.
        make_supply(
            self.project,
            status=SupplyStatus.RECEIVED,
            estimated_unit_price=Decimal("99.00"),
            actual_unit_price=Decimal("2.00"),
        )
        totals = self.totals()
        self.assertAmount(totals.total_to_buy, "21.25")
        self.assertAmount(totals.total_ordered, "7.10")
        self.assertAmount(totals.total_acquired, "8.65")
        self.assertAmount(totals.grand_total, "37.00")
        self.assertAmount(totals.budget_limit, "100.00")
        self.assertAmount(totals.budget_remaining, "63.00")
        self.assertIs(totals.is_over_budget, False)

    def test_exactly_on_budget(self) -> None:
        self.add(SupplyStatus.TO_BUY, "60.00")
        self.add(SupplyStatus.RECEIVED, "40.00")
        totals = self.totals()
        self.assertAmount(totals.budget_remaining, "0.00")
        self.assertIs(totals.is_over_budget, False)

    def test_over_budget(self) -> None:
        self.add(SupplyStatus.ORDERED, "100.01")
        totals = self.totals()
        self.assertAmount(totals.budget_remaining, "-0.01")
        self.assertIs(totals.is_over_budget, True)

    def test_zero_budget(self) -> None:
        self.project.budget_limit = Decimal("0.00")
        self.project.save()
        self.assertIs(self.totals().is_over_budget, False)
        self.add(SupplyStatus.TO_BUY, "0.01")
        self.assertIs(self.totals().is_over_budget, True)

    def test_project_without_budget(self) -> None:
        self.project.budget_limit = None
        self.project.save()
        self.add(SupplyStatus.TO_BUY, "12.00")
        totals = self.totals()
        self.assertAmount(totals.grand_total, "12.00")
        self.assertIsNone(totals.budget_limit)
        self.assertIsNone(totals.budget_remaining)
        self.assertIsNone(totals.is_over_budget)

    def test_other_project_supplies_ignored(self) -> None:
        other = make_project(name="Autre projet", slug="autre-projet")
        make_supply(other, estimated_unit_price=Decimal("50.00"))
        self.add(SupplyStatus.TO_BUY, "5.00")
        self.assertAmount(self.totals().grand_total, "5.00")

    def test_single_query(self) -> None:
        self.add(SupplyStatus.TO_BUY, "1.00")
        self.add(SupplyStatus.RECEIVED, "2.00")
        self.project.refresh_from_db()
        with self.assertNumQueries(1):
            project_supply_totals(self.project)
