"""Unfold admin of the catalog (docs/ARCHITECTURE_MASTER.md section 7.3).

A quantity is typed once, when the item is added; it never changes from a form
afterwards. Every quantity goes through ``inventory/services/stock.py``, so that
the movements of an item always add up to it.
"""
from django.contrib import admin
from django.db.models import F, Q, QuerySet
from django.forms import ModelForm
from django.http import HttpRequest
from django.utils.formats import localize
from unfold.admin import ModelAdmin
from unfold.decorators import display

from inventory.models import Inventory, InventoryItem, ItemCategory
from inventory.services.stock import create_item


@admin.register(Inventory)
class InventoryAdmin(ModelAdmin):
    """Places holding stock; the slug is filled in from the name while typing."""

    list_display = ["name", "slug", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name", "description"]
    prepopulated_fields = {"slug": ("name",)}


@admin.register(ItemCategory)
class ItemCategoryAdmin(ModelAdmin):
    """Kinds of items; the slug is filled in from the name while typing."""

    list_display = ["name", "slug", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ("name",)}


class LowStockFilter(admin.SimpleListFilter):
    """Filter on whether an item must be restocked, inactive items included.

    ``search_inventory(low_stock_only=True)`` would hide the inactive items,
    which the "actif" filter is there to leave out.
    """

    title = "stock bas"
    parameter_name = "low_stock"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> list[tuple[str, str]]:
        return [("yes", "Stock bas"), ("no", "Stock suffisant")]

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[InventoryItem]
    ) -> QuerySet[InventoryItem]:
        """Apply the rule of ``InventoryItem.is_low_stock``, which SQL cannot call."""
        low_stock = Q(min_stock_alert__gt=0, quantity__lte=F("min_stock_alert"))
        if self.value() == "yes":
            return queryset.filter(low_stock)
        if self.value() == "no":
            return queryset.exclude(low_stock)
        return queryset


@admin.register(InventoryItem)
class InventoryItemAdmin(ModelAdmin):
    """Items of every inventory, found by name, reference, bin or specs."""

    list_display = [
        "inventory",
        "bin_code_display",
        "name",
        "reference",
        "category",
        "quantity_display",
        "condition",
        "low_stock_display",
        "is_active",
    ]
    # By default the first column, the inventory, would open the item.
    list_display_links = ["name"]
    list_filter = ["inventory", "category", "condition", "is_active", LowStockFilter]
    list_select_related = ["inventory", "category"]
    search_fields = ["name", "reference", "bin_code", "specs", "inventory__name"]
    autocomplete_fields = ["documents"]
    fields = [
        "inventory",
        "bin_code",
        "name",
        "reference",
        "category",
        "quantity",
        "unit",
        "min_stock_alert",
        "condition",
        "specs",
        "datasheet_url",
        "photo",
        "documents",
        "is_active",
    ]

    def get_readonly_fields(
        self, request: HttpRequest, obj: InventoryItem | None = None
    ) -> list[str]:
        """Lock the quantity once the item exists: a POST holding another one is ignored."""
        return [] if obj is None else ["quantity"]

    def save_model(
        self, request: HttpRequest, obj: InventoryItem, form: ModelForm, change: bool
    ) -> None:
        """Add an item through ``create_item``, which records its opening stock.

        The admin keeps using ``obj`` afterwards (documents, history entry,
        redirect): it takes the state of the row the service inserted.
        ``concrete_fields`` leaves ``documents`` out: a many-to-many is linked
        by ``save_related``, once the item exists.
        """
        if change:
            super().save_model(request, obj, form, change)
            return
        # Read from obj rather than cleaned_data: Django has already applied the
        # model defaults and turned the upload into a storable photo.
        values = {
            field.name: getattr(obj, field.name)
            for field in obj._meta.concrete_fields
            if field.name in form.cleaned_data
        }
        item = create_item(performed_by=request.user, **values)
        obj.__dict__.update(item.__dict__)

    @display(description="Code de bac", ordering="bin_code", label=True)
    def bin_code_display(self, item: InventoryItem) -> str:
        """Bin code as a badge, easy to spot when walking to the shelf."""
        return item.bin_code

    @display(description="Quantité", ordering="quantity")
    def quantity_display(self, item: InventoryItem) -> str:
        """Quantity with its unit."""
        return f"{localize(item.quantity)} {item.unit}"

    @display(description="Stock", label={"low": "danger"})
    def low_stock_display(self, item: InventoryItem) -> tuple[str, str] | str:
        """Red badge on an item to restock; a dash otherwise."""
        return ("low", "Stock bas") if item.is_low_stock else ""
