"""Unfold admin of the inventory (docs/ARCHITECTURE_MASTER.md section 7.3).

A quantity is typed when the item is added; afterwards it only changes through
the "Ajuster le stock" page and the list actions. Every quantity goes through
``inventory/services/stock.py``, so that the movements of an item always add up
to it.
"""
import logging
from decimal import Decimal
from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Q, QuerySet
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils.formats import localize
from django.utils.html import format_html
from django.utils.safestring import SafeString
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import display

from inventory.forms import StockAdjustmentForm, StockOperation
from inventory.models import (
    Inventory,
    InventoryItem,
    ItemCategory,
    MovementReason,
    StockMovement,
)
from inventory.services.stock import adjust_stock, create_item, set_stock

logger = logging.getLogger(__name__)


def _with_unit(quantity: Decimal, item: InventoryItem) -> str:
    """Quantity in French format, followed by the unit of the item."""
    return f"{localize(quantity)} {item.unit}"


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


class ReadOnlyMovementMixin:
    """Stock history: written by the stock service, never from the admin."""

    def has_add_permission(
        self, request: HttpRequest, obj: InventoryItem | None = None
    ) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: InventoryItem | StockMovement | None = None
    ) -> bool:
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: InventoryItem | StockMovement | None = None
    ) -> bool:
        return False

    @display(description="Variation", ordering="delta")
    def delta_display(self, movement: StockMovement) -> str:
        """Signed change: an entry shows its plus sign."""
        sign = "+" if movement.delta > 0 else ""
        return f"{sign}{localize(movement.delta)}"


class StockMovementInline(ReadOnlyMovementMixin, TabularInline):
    """History of one item, newest first (``StockMovement.Meta.ordering``)."""

    model = StockMovement
    extra = 0
    fields = [
        "created_at",
        "delta_display",
        "quantity_after",
        "reason",
        "performed_by",
        "reference_note",
    ]
    readonly_fields = fields

    def get_queryset(self, request: HttpRequest) -> QuerySet[StockMovement]:
        """Read the authors and the item (named in each row title) in one query."""
        return super().get_queryset(request).select_related("item", "performed_by")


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
    inlines = [StockMovementInline]
    actions = ["remove_one_unit", "add_one_unit"]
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
        return [] if obj is None else ["quantity", "adjust_stock_link"]

    def get_fields(
        self, request: HttpRequest, obj: InventoryItem | None = None
    ) -> list[str]:
        """Show the adjust link under the quantity, to users allowed to change the stock."""
        fields = list(super().get_fields(request, obj))
        if obj is not None and self.has_change_permission(request, obj):
            fields.insert(fields.index("quantity") + 1, "adjust_stock_link")
        return fields

    def get_list_display(self, request: HttpRequest) -> list[str]:
        """Add the adjust link, chosen per request: a display method cannot see it."""
        columns = list(super().get_list_display(request))
        if self.has_change_permission(request):
            columns.append("adjust_stock_link")
        return columns

    def get_inlines(
        self, request: HttpRequest, obj: InventoryItem | None
    ) -> list[type[TabularInline]]:
        """An item being added has no history yet."""
        return [] if obj is None else list(super().get_inlines(request, obj))

    def get_deleted_objects(
        self, objs: Any, request: HttpRequest
    ) -> tuple[list[Any], dict[str, int], set[str], list[Any]]:
        """Explain that the history protects an item, not that a right is missing.

        ``StockMovementAdmin`` forbids deletions, so Django also reports a
        missing permission on the protecting movements, and the delete pages
        show that reason first: no right could ever lift it. Dropping it opens
        nothing, since Django deletes nothing while an object is protected.
        """
        to_delete, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        if protected:
            perms_needed = perms_needed - {StockMovement._meta.verbose_name}
        return to_delete, model_count, perms_needed, protected

    def get_urls(self) -> list[URLPattern]:
        """Add the adjust page before the default URLs, whose patterns would catch it."""
        custom = [
            path(
                "<int:object_id>/adjust-stock/",
                self.admin_site.admin_view(self.adjust_stock_view),
                name="inventory_inventoryitem_adjust_stock",
            ),
        ]
        return [*custom, *super().get_urls()]

    def adjust_stock_view(self, request: HttpRequest, object_id: int) -> HttpResponse:
        """Change the stock of one item by any quantity, or set it to a counted one.

        A service error is shown above the form by its messages only: a model
        validation error may name a field this form does not have
        (``quantity_after``), which ``add_error`` would refuse.
        """
        if not self.has_change_permission(request):
            raise PermissionDenied
        item = get_object_or_404(
            InventoryItem.objects.select_related("inventory"), pk=object_id
        )
        item_url = reverse("admin:inventory_inventoryitem_change", args=[item.pk])
        form = StockAdjustmentForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            try:
                movement = self._record_adjustment(item, form.cleaned_data, request)
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                self.message_user(
                    request,
                    f"{item} : {_with_unit(movement.quantity_after, item)} en stock.",
                    messages.SUCCESS,
                )
                return redirect(item_url)
        context = {
            **self.admin_site.each_context(request),
            "title": "Ajuster le stock",
            "opts": self.opts,
            "item": item,
            "current_quantity": _with_unit(item.quantity, item),
            "form": form,
            "item_url": item_url,
        }
        return TemplateResponse(
            request, "admin/inventory/inventoryitem/adjust_stock.html", context
        )

    @staticmethod
    def _record_adjustment(
        item: InventoryItem, data: dict[str, Any], request: HttpRequest
    ) -> StockMovement:
        """Turn the operation typed by the user into the matching service call."""
        quantity = data["quantity"]
        author = {"performed_by": request.user, "reference_note": data["reference_note"]}
        if data["operation"] == StockOperation.COUNT:
            return set_stock(item.pk, quantity, **author)
        if data["operation"] == StockOperation.ENTRY:
            return adjust_stock(item.pk, quantity, MovementReason.RESTOCK, **author)
        return adjust_stock(item.pk, -quantity, MovementReason.CONSUMED, **author)

    @admin.action(description="Retirer 1 unité (Consommé)", permissions=["change"])
    def remove_one_unit(
        self, request: HttpRequest, queryset: QuerySet[InventoryItem]
    ) -> None:
        """Take one unit out of each selected item."""
        self._move_one_unit(
            request, queryset, Decimal("-1"), MovementReason.CONSUMED, "1 unité retirée"
        )

    @admin.action(description="Ajouter 1 unité (Réappro)", permissions=["change"])
    def add_one_unit(
        self, request: HttpRequest, queryset: QuerySet[InventoryItem]
    ) -> None:
        """Put one unit into each selected item."""
        self._move_one_unit(
            request, queryset, Decimal("1"), MovementReason.RESTOCK, "1 unité ajoutée"
        )

    def _move_one_unit(
        self,
        request: HttpRequest,
        queryset: QuerySet[InventoryItem],
        delta: Decimal,
        reason: MovementReason,
        done: str,
    ) -> None:
        """Apply ``delta`` item by item: a refusal is reported without stopping the others."""
        changed = 0
        for item in queryset:
            try:
                adjust_stock(item.pk, delta, reason, performed_by=request.user)
            except ValidationError as error:
                logger.warning("Stock change of item %s refused: %s", item.pk, error.messages)
                self.message_user(
                    request, f"{item} : {' '.join(error.messages)}", messages.ERROR
                )
            else:
                changed += 1
        if changed:
            self.message_user(request, f"{done} sur {changed} article(s).", messages.SUCCESS)

    @display(description="Ajustement")
    def adjust_stock_link(self, item: InventoryItem) -> SafeString:
        """Link to the adjust page of the item."""
        return format_html(
            '<a href="{}">Ajuster le stock</a>',
            reverse("admin:inventory_inventoryitem_adjust_stock", args=[item.pk]),
        )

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
        return _with_unit(item.quantity, item)

    @display(description="Stock", label={"low": "danger"})
    def low_stock_display(self, item: InventoryItem) -> tuple[str, str] | str:
        """Red badge on an item to restock; a dash otherwise."""
        return ("low", "Stock bas") if item.is_low_stock else ""


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyMovementMixin, ModelAdmin):
    """History of every item, read-only: a mistake is corrected by a new movement."""

    list_display = [
        "created_at",
        "item",
        "delta_display",
        "quantity_after",
        "reason",
        "performed_by",
        "reference_note",
    ]
    list_filter = ["reason", "item__inventory"]
    list_select_related = ["item", "performed_by"]
    search_fields = ["item__name", "item__reference"]
