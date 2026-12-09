"""Admin forms of the budget app.

A form only collects and checks input; extra fields that are not model fields
are handed to a service by the admin, never written to a model here.
"""
from decimal import Decimal
from typing import Any

from django import forms
from django.utils import timezone
from unfold.widgets import (
    UnfoldAdminCheckboxSelectMultipleWidget,
    UnfoldAdminDecimalFieldWidget,
    UnfoldAdminFileFieldWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminSingleDateWidget,
    UnfoldAdminTextareaWidget,
    UnfoldAdminTextInputWidget,
)

from budget.models import (
    AMOUNT_NOT_POSITIVE_MESSAGE,
    BankAccount,
    HouseholdMember,
    Transaction,
)
from budget.services.transactions import (
    ENTRY_TYPES,
    OPENING_BALANCE_EXISTS_MESSAGE,
    TRANSFER_SAME_ACCOUNT_MESSAGE,
    has_opening_balance,
)
from documents.models import Document

OPENING_BALANCE_DATE_REQUIRED_MESSAGE = "Indiquez la date du solde initial."
OPENING_BALANCE_AMOUNT_REQUIRED_MESSAGE = (
    "Indiquez le montant du solde initial, ou effacez sa date."
)


class BankAccountForm(forms.ModelForm):
    """Account form with an optional opening balance.

    Used on the add page, and on the change page while the account has no
    opening balance that is not reversed (docs/SPEC.md section 5.2). Both extra
    fields go together: an amount without a date (or the reverse) is refused,
    since the date places the opening balance in the running balance. Left
    empty, no opening balance is created; a zero amount is a real opening
    balance of 0.00.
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
        if (
            amount is not None
            and self.instance.pk is not None
            and has_opening_balance(self.instance)
        ):
            # Recorded meanwhile (another tab): refused here, next to the field,
            # rather than by the service once the form is accepted.
            self.add_error("initial_balance", OPENING_BALANCE_EXISTS_MESSAGE)
        return cleaned_data


class TransactionCreationForm(forms.ModelForm):
    """Entry form of an income or an expense; the row is written by ``create_transaction``.

    The amount and the members are form fields named unlike the model's
    (``entered_amount``, ``concerned_members``): Django never copies them onto
    the instance nor into the many-to-many table, so the service's insert is
    the only write. The model validation of the form (period, label, account)
    therefore skips the sign constraints, which reference ``amount``: they hold
    by construction, since the service applies the sign from the type.
    """

    entered_amount = forms.DecimalField(
        label="Montant",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        error_messages={"min_value": AMOUNT_NOT_POSITIVE_MESSAGE},
        widget=UnfoldAdminDecimalFieldWidget,
        help_text="Toujours positif : le signe (crédit ou débit) est déduit du type.",
    )
    concerned_members = forms.ModelMultipleChoiceField(
        label="Membres concernés",
        queryset=HouseholdMember.objects.filter(is_active=True),
        required=False,
        widget=UnfoldAdminCheckboxSelectMultipleWidget,
        help_text="Aucun membre coché : l'opération concerne tout le foyer.",
    )

    class Meta:
        model = Transaction
        fields = [
            "transaction_type",
            "account",
            "date",
            "period",
            "label",
            "category",
            "income_type",
            "notes",
        ]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Offer only the types entered by hand; the others have their own screen."""
        super().__init__(*args, **kwargs)
        type_field = self.fields["transaction_type"]
        type_field.choices = [
            (value, label)
            for value, label in type_field.choices
            if value == "" or value in ENTRY_TYPES
        ]


class TransactionDocumentForm(forms.ModelForm):
    """Upload form of a receipt for one transaction; the document is written by a service.

    A ModelForm of ``Document`` so that the vault's own rules (allowed
    extensions, period format, title length) are checked with their messages,
    next to each field. ``save()`` is never called: ``attach_new_document``
    creates the document through ``documents.services.create_document``.
    """

    class Meta:
        model = Document
        fields = ["title", "file", "period", "tags", "notes"]
        widgets = {
            "title": UnfoldAdminTextInputWidget,
            "file": UnfoldAdminFileFieldWidget,
            "period": UnfoldAdminTextInputWidget,
            "tags": UnfoldAdminCheckboxSelectMultipleWidget,
            "notes": UnfoldAdminTextareaWidget,
        }


class InternalTransferForm(forms.Form):
    """Entry form of an internal transfer; both legs are written by ``create_internal_transfer``.

    A plain Form, not a ModelForm: a transfer is two ledger rows, which no
    single model instance describes, and nothing here must ever be saved by
    the form itself. The form checks what it can show next to a field (two
    distinct accounts, a positive amount); the service checks the same rules
    again, since it is the only guarantee for every other caller.

    Only active accounts are offered: a closed account takes no new movement.
    No period field: the legs take the month of the date (transfers are
    ignored by every figure of the period, docs/SPEC.md section 4.3).
    """

    source_account = forms.ModelChoiceField(
        label="Compte source",
        queryset=BankAccount.objects.filter(is_active=True),
        widget=UnfoldAdminSelectWidget,
        help_text="Compte débité.",
    )
    destination_account = forms.ModelChoiceField(
        label="Compte destination",
        queryset=BankAccount.objects.filter(is_active=True),
        widget=UnfoldAdminSelectWidget,
        help_text="Compte crédité.",
    )
    amount = forms.DecimalField(
        label="Montant",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        error_messages={"min_value": AMOUNT_NOT_POSITIVE_MESSAGE},
        widget=UnfoldAdminDecimalFieldWidget,
        help_text="Toujours positif : débité de la source, crédité sur la destination.",
    )
    date = forms.DateField(
        label="Date",
        initial=timezone.localdate,
        widget=UnfoldAdminSingleDateWidget,
    )
    label = forms.CharField(
        label="Libellé", max_length=200, widget=UnfoldAdminTextInputWidget
    )
    notes = forms.CharField(
        label="Notes", required=False, widget=UnfoldAdminTextareaWidget
    )

    def clean(self) -> dict[str, Any]:
        """Refuse a transfer to the same account, next to the destination field."""
        cleaned_data = super().clean()
        source = cleaned_data.get("source_account")
        destination = cleaned_data.get("destination_account")
        if source is not None and source == destination:
            self.add_error("destination_account", TRANSFER_SAME_ACCOUNT_MESSAGE)
        return cleaned_data
