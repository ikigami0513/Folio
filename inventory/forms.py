"""Admin forms of the inventory app.

A form only collects and checks input; the admin hands it to
``inventory/services/stock.py``, the only code that changes a quantity.
"""
from decimal import Decimal
from typing import Any

from django import forms
from django.db import models
from unfold.widgets import (
    UnfoldAdminDecimalFieldWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminTextInputWidget,
)

from inventory.models import QUANTITY_NEGATIVE_MESSAGE

QUANTITY_NOT_POSITIVE_MESSAGE = "La quantité à ajouter ou à retirer doit être supérieure à zéro."


class StockOperation(models.TextChoices):
    """What the user did with the stock; never stored, unlike ``MovementReason``."""

    ENTRY = "ENTRY", "Entrée (réapprovisionnement)"
    EXIT = "EXIT", "Sortie (consommation)"
    COUNT = "COUNT", "Comptage (quantité réelle en stock)"


class StockAdjustmentForm(forms.Form):
    """Entry form of one stock change; the user never types a sign.

    A plain Form: the typed quantity is a difference or a total depending on
    the operation, which no model field describes.
    """

    operation = forms.ChoiceField(
        label="Opération", choices=StockOperation, widget=UnfoldAdminSelectWidget
    )
    quantity = forms.DecimalField(
        label="Quantité",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0"),
        error_messages={"min_value": QUANTITY_NEGATIVE_MESSAGE},
        widget=UnfoldAdminDecimalFieldWidget,
        help_text=(
            "Toujours sans signe. Entrée ou sortie : quantité ajoutée ou retirée. "
            "Comptage : quantité totale constatée."
        ),
    )
    reference_note = forms.CharField(
        label="Note", required=False, max_length=255, widget=UnfoldAdminTextInputWidget
    )

    def clean(self) -> dict[str, Any]:
        """Refuse a zero entry or exit under its field; an empty bin can be counted."""
        cleaned_data = super().clean()
        if (
            cleaned_data.get("quantity") == 0
            and cleaned_data.get("operation") in (StockOperation.ENTRY, StockOperation.EXIT)
        ):
            self.add_error("quantity", QUANTITY_NOT_POSITIVE_MESSAGE)
        return cleaned_data
