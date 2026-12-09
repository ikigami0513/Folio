"""Unfold admin of the household budget (docs/SPEC.md section 5.2).

The admin reads models and calls ``budget/services/``; it never writes a
``Transaction`` itself: every ledger write goes through a service.
"""
import logging
from decimal import Decimal
from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, QuerySet
from django.forms import ModelForm
from django.http import HttpRequest
from django.utils.formats import number_format
from unfold.admin import ModelAdmin
from unfold.decorators import display

from budget.forms import BankAccountCreationForm
from budget.models import (
    BankAccount,
    ExpenseCategory,
    HouseholdMember,
    IncomeType,
    RecurringExpense,
)
from budget.services.balances import AccountProvisioning, account_provisioning
from budget.services.recurring import (
    active_recurring_expenses,
    current_period,
    pay_recurring_expense,
)
from budget.services.transactions import create_opening_balance

logger = logging.getLogger(__name__)


def _euros(amount: Decimal) -> str:
    """Format an amount the French way, with two decimals: ``664,81 €``."""
    return f"{number_format(amount, decimal_pos=2)} €"


@admin.register(HouseholdMember)
class HouseholdMemberAdmin(ModelAdmin):
    """Household profiles; a member who leaves is deactivated, never deleted."""

    list_display = ["__str__", "user__username", "is_active"]
    list_filter = ["is_active"]
    list_select_related = ["user"]
    # Also required by the autocomplete of members in the other admins.
    search_fields = ["user__username", "user__first_name", "user__last_name"]
    autocomplete_fields = ["documents"]

    def get_readonly_fields(
        self, request: HttpRequest, obj: HouseholdMember | None = None
    ) -> list[str]:
        """Lock the user once the member exists.

        Changing it would hand the member's past incomes, transactions and
        prorata history to another person, without any trace in the ledger.
        """
        if obj is not None:
            return ["user"]
        return []


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(ModelAdmin):
    """Expense categories; retired by ``is_active=False`` (the ledger protects them)."""

    list_display = ["name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]  # required by the autocomplete of categories


@admin.register(IncomeType)
class IncomeTypeAdmin(ModelAdmin):
    """Income types; retired by ``is_active=False`` (the ledger protects them)."""

    list_display = ["name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]


@admin.register(BankAccount)
class BankAccountAdmin(ModelAdmin):
    """Bank accounts, listed with their computed balance and provisioning status."""

    list_display = [
        "__str__",
        "account_type",
        "current_balance_display",
        "provisioning_display",
        "is_active",
    ]
    list_filter = ["account_type", "is_active"]
    search_fields = ["bank_name", "name"]  # required by the autocomplete of accounts
    autocomplete_fields = ["owners", "documents"]

    def get_form(
        self,
        request: HttpRequest,
        obj: BankAccount | None = None,
        change: bool = False,
        **kwargs: Any,
    ) -> type[ModelForm]:
        """Use the creation form, with its opening balance fields, on the add page only."""
        if obj is None:
            kwargs["form"] = BankAccountCreationForm
        return super().get_form(request, obj, change, **kwargs)

    def save_model(
        self, request: HttpRequest, obj: BankAccount, form: ModelForm, change: bool
    ) -> None:
        """Save the account, then record its opening balance through the service.

        The admin runs the whole POST in ``transaction.atomic()``: if the
        opening balance failed, the new account would be rolled back with it.
        """
        super().save_model(request, obj, form, change)
        amount = form.cleaned_data.get("initial_balance")
        if not change and amount is not None:
            create_opening_balance(
                account=obj, amount=amount, date=form.cleaned_data["initial_balance_date"]
            )

    @staticmethod
    def _provisioning(account: BankAccount) -> AccountProvisioning:
        """Compute the account's status for the current month, once per listed row.

        Both columns need it; the result is kept on the row instance, which
        lives for one request only (the ModelAdmin itself is shared by all).
        """
        cached = getattr(account, "_provisioning_cache", None)
        if cached is None:
            cached = account_provisioning(account)
            account._provisioning_cache = cached
        return cached

    @display(description="Solde actuel")
    def current_balance_display(self, account: BankAccount) -> str:
        """Balance computed from the ledger (no balance is stored)."""
        return _euros(self._provisioning(account).current_balance)

    @display(
        description="Approvisionnement du mois",
        label={"ok": "success", "warning": "danger"},
    )
    def provisioning_display(self, account: BankAccount) -> tuple[str, str] | str:
        """Green badge if the balance covers the month's remaining charges, red otherwise.

        Alerts only concern active accounts (docs/SPEC.md 4.5): an inactive one
        shows a dash.
        """
        if not account.is_active:
            return ""
        status = self._provisioning(account)
        if status.has_warning:
            return ("warning", f"À approvisionner : {_euros(status.shortfall)}")
        return ("ok", "OK")


@admin.register(RecurringExpense)
class RecurringExpenseAdmin(ModelAdmin):
    """Catalogue of fixed charges, with their status this month and a pay action."""

    list_display = [
        "label",
        "amount",
        "day_of_month",
        "account",
        "category",
        "month_status",
        "is_active",
    ]
    list_filter = ["is_active", "account", "category"]
    list_select_related = ["account", "category"]
    search_fields = ["label"]
    autocomplete_fields = ["category", "account", "members"]
    actions = ["pay_for_current_month"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[RecurringExpense]:
        """Annotate each charge with its status this month, in the list query itself.

        Built from ``active_recurring_expenses``, the services' only definition
        of "due" and "paid": the admin never restates the rules. Two EXISTS
        subqueries instead of two queries per listed charge.
        """
        due = active_recurring_expenses().filter(pk=OuterRef("pk"))
        return super().get_queryset(request).annotate(
            month_is_due=Exists(due),
            month_is_paid=Exists(due.filter(is_paid=True)),
        )

    @display(description="Ce mois-ci", label={"paid": "success", "due": "warning"})
    def month_status(self, charge: RecurringExpense) -> tuple[str, str] | str:
        """Paid / to pay this month; a dash when the charge is not due (inactive, out of dates)."""
        if not charge.month_is_due:
            return ""
        if charge.month_is_paid:
            return ("paid", "Payée")
        return ("due", "À payer")

    def has_pay_permission(self, request: HttpRequest) -> bool:
        """Paying a charge inserts a ledger row: it takes the right to add transactions."""
        return request.user.has_perm("budget.add_transaction")

    @admin.action(description="Pointer comme payé pour le mois en cours", permissions=["pay"])
    def pay_for_current_month(
        self, request: HttpRequest, queryset: QuerySet[RecurringExpense]
    ) -> None:
        """Pay each selected charge for the current month, at its usual amount.

        Each payment is its own transaction (``pay_recurring_expense``): a charge
        already paid or not due is reported as a warning and skipped, without
        cancelling the others.
        """
        period = current_period()
        paid_count = 0
        for charge in queryset:
            try:
                pay_recurring_expense(charge, period=period)
            except ValidationError as error:
                logger.warning("Payment of recurring expense %s refused: %s", charge.pk, error.messages)
                self.message_user(
                    request, f"{charge} : {' '.join(error.messages)}", messages.WARNING
                )
            else:
                paid_count += 1
        if paid_count:
            self.message_user(
                request, f"{paid_count} charge(s) pointée(s) pour {period}.", messages.SUCCESS
            )
