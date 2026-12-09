"""Admin forms of the budget app.

A form only collects and checks input; extra fields that are not model fields
are handed to a service by the admin, never written to a model here.
"""
from typing import Any

from django import forms
from unfold.widgets import UnfoldAdminDecimalFieldWidget, UnfoldAdminSingleDateWidget

from budget.models import BankAccount

OPENING_BALANCE_DATE_REQUIRED_MESSAGE = "Indiquez la date du solde initial."
OPENING_BALANCE_AMOUNT_REQUIRED_MESSAGE = (
    "Indiquez le montant du solde initial, ou effacez sa date."
)


class BankAccountCreationForm(forms.ModelForm):
    """Account creation form with an optional opening balance.

    Both extra fields go together: an amount without a date (or the reverse)
    is refused, since the date places the opening balance in the running
    balance. Left empty, the account starts without an opening balance; a
    zero amount is a real opening balance of 0.00.
    """

    initial_balance = forms.DecimalField(
        label="Solde initial",
        required=False,
        max_digits=10,
        decimal_places=2,
        widget=UnfoldAdminDecimalFieldWidget,
        help_text=(
            "Solde du compte avant son suivi dans Folio : positif, nul ou négatif. "
            "Laisser vide pour ne pas en créer."
        ),
    )
    initial_balance_date = forms.DateField(
        label="Date du solde initial",
        required=False,
        widget=UnfoldAdminSingleDateWidget,
        help_text="Date du relevé ; antérieure aux premières opérations saisies.",
    )

    class Meta:
        model = BankAccount
        fields = "__all__"

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean()
        amount = cleaned_data.get("initial_balance")
        balance_date = cleaned_data.get("initial_balance_date")
        if amount is not None and balance_date is None:
            if not self.has_error("initial_balance_date"):  # not already "invalid date"
                self.add_error("initial_balance_date", OPENING_BALANCE_DATE_REQUIRED_MESSAGE)
        elif amount is None and balance_date is not None:
            if not self.has_error("initial_balance"):
                self.add_error("initial_balance", OPENING_BALANCE_AMOUNT_REQUIRED_MESSAGE)
        return cleaned_data
