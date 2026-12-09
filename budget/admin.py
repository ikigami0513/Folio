"""Unfold admin of the household budget (docs/SPEC.md section 5.2).

The admin reads models and calls ``budget/services/``; it never writes a
``Transaction`` itself: every ledger write goes through a service.
"""
import logging
import uuid
from decimal import Decimal
from typing import Any

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, QuerySet
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils.html import format_html, format_html_join
from django.utils.http import urlencode
from django.utils.safestring import SafeString, mark_safe
from django.views.decorators.http import require_POST
from unfold.admin import ModelAdmin
from unfold.decorators import display

from budget.formatting import euros
from budget.forms import (
    BankAccountForm,
    InternalTransferForm,
    TransactionCreationForm,
    TransactionDocumentForm,
)
from budget.models import (
    BankAccount,
    ExpenseCategory,
    HouseholdMember,
    IncomeType,
    RecurringExpense,
    Transaction,
    TransactionDocument,
)
from budget.services.balances import (
    AccountProvisioning,
    account_provisioning,
    with_running_balance,
)
from budget.services.recurring import (
    active_recurring_expenses,
    current_period,
    pay_recurring_expense,
)
from budget.services.transactions import (
    attach_new_document,
    create_internal_transfer,
    create_opening_balance,
    create_transaction,
    has_opening_balance,
    reverse_transaction,
)

logger = logging.getLogger(__name__)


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
        """Offer the opening balance fields while the account has none (docs/SPEC.md 5.2).

        On the add page, and on the change page of an account created without
        an opening balance or whose opening balance was reversed: otherwise no
        screen could record one (``TransactionAdmin`` refuses that type).
        """
        if obj is None or not has_opening_balance(obj):
            kwargs["form"] = BankAccountForm
        return super().get_form(request, obj, change, **kwargs)

    def save_model(
        self, request: HttpRequest, obj: BankAccount, form: ModelForm, change: bool
    ) -> None:
        """Save the account, then record its opening balance through the service.

        The fields exist only when the account has no opening balance; without
        them, ``cleaned_data`` has no amount and nothing is recorded. The admin
        runs the whole POST in ``transaction.atomic()``: if the opening balance
        failed, the account changes would be rolled back with it.
        """
        super().save_model(request, obj, form, change)
        amount = form.cleaned_data.get("initial_balance")
        if amount is not None:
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
        return euros(self._provisioning(account).current_balance)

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
            return ("warning", f"À approvisionner : {euros(status.shortfall)}")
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

    def get_urls(self) -> list[URLPattern]:
        """Add the pay view before the default URLs, whose ``<path:object_id>/`` would catch it."""
        custom = [
            path(
                "<int:object_id>/pay/",
                self.admin_site.admin_view(require_POST(self.pay_view)),
                name="budget_recurringexpense_pay",
            ),
        ]
        return [*custom, *super().get_urls()]

    def pay_view(self, request: HttpRequest, object_id: int) -> HttpResponse:
        """Pay one charge on the period posted by the dashboard, then show that period again.

        POST only (``require_POST``): a GET must never write to the ledger.
        ``admin_view`` checks the login and the CSRF token. The period is the one
        displayed on the dashboard; the payment is dated today, so a late payment
        lands on the month it belongs to. A refusal of the service (already paid,
        not due, malformed period) is shown as a warning, like the bulk action.
        """
        if not self.has_pay_permission(request):
            raise PermissionDenied
        charge = get_object_or_404(RecurringExpense, pk=object_id)
        period = request.POST.get("period", "")
        try:
            tx = pay_recurring_expense(charge, period=period or None)
        except ValidationError as error:
            logger.warning("Payment of recurring expense %s refused: %s", charge.pk, error.messages)
            self.message_user(
                request, f"{charge} : {' '.join(error.messages)}", messages.WARNING
            )
        else:
            self.message_user(
                request,
                f"{charge} pointée pour {tx.period} ({euros(-tx.amount)}).",
                messages.SUCCESS,
            )
        dashboard_url = reverse("admin:index")
        if period:
            dashboard_url += "?" + urlencode({"period": period})
        return redirect(dashboard_url)


class ReversedFilter(admin.SimpleListFilter):
    """Filter on whether a row has been cancelled by a reversal."""

    title = "annulation"
    parameter_name = "reversed"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> list[tuple[str, str]]:
        return [("yes", "Annulée"), ("no", "Non annulée")]

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[Transaction]
    ) -> QuerySet[Transaction]:
        """Filter on the ``is_reversed`` annotation of ``TransactionAdmin.get_queryset``."""
        if self.value() == "yes":
            return queryset.filter(is_reversed=True)
        if self.value() == "no":
            return queryset.filter(is_reversed=False)
        return queryset


class DocumentsFilter(admin.SimpleListFilter):
    """Filter on whether a row has at least one receipt attached."""

    title = "justificatif"
    parameter_name = "documents"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> list[tuple[str, str]]:
        return [("yes", "Avec justificatif"), ("no", "Sans justificatif")]

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[Transaction]
    ) -> QuerySet[Transaction]:
        """Filter on the ``has_documents`` annotation of ``TransactionAdmin.get_queryset``."""
        if self.value() == "yes":
            return queryset.filter(has_documents=True)
        if self.value() == "no":
            return queryset.filter(has_documents=False)
        return queryset


@admin.register(Transaction)
class TransactionAdmin(ModelAdmin):
    """The ledger, read-only: rows are listed and added, never changed nor deleted.

    Every write goes through ``budget/services/transactions.py``; a mistake is
    cancelled by a reversal (docs/SPEC.md section 3.5).
    """

    list_display = [
        "date",
        "period",
        "label",
        "account",
        "transaction_type",
        "amount_display",
        "running_balance_display",
        "status_display",
    ]
    list_filter = [
        "period",
        "account",
        "transaction_type",
        "category",
        ReversedFilter,
        DocumentsFilter,
    ]
    list_select_related = ["account"]
    search_fields = ["label"]
    ordering = ["-date", "-id"]
    autocomplete_fields = ["account", "category", "income_type"]
    actions = ["reverse_selected"]
    add_fields = [
        "transaction_type",
        "account",
        "entered_amount",
        "date",
        "period",
        "label",
        "category",
        "income_type",
        "concerned_members",
        "notes",
    ]

    def get_queryset(self, request: HttpRequest) -> QuerySet[Transaction]:
        """Annotate each row with its running balance, reversal and receipt status.

        ``with_running_balance`` uses a correlated subquery over the whole
        account: the changelist filters, added afterwards to this queryset,
        never change the figures (docs/SPEC.md section 4.1). ``is_reversed`` and
        ``has_documents`` are EXISTS subqueries in the list query itself: no
        query per row, and no JOIN that would repeat a row with two receipts.
        The receipts of the listed rows are read in one extra query.
        """
        return (
            with_running_balance(super().get_queryset(request))
            .annotate(
                is_reversed=Exists(
                    Transaction.objects.filter(reversed_transaction=OuterRef("pk"))
                ),
                has_documents=Exists(
                    TransactionDocument.objects.filter(transaction=OuterRef("pk"))
                ),
            )
            .prefetch_related("documents")
        )

    def get_form(
        self,
        request: HttpRequest,
        obj: Transaction | None = None,
        change: bool = False,
        **kwargs: Any,
    ) -> type[ModelForm]:
        """Use the entry form on the add page; the detail page keeps the read-only default."""
        if obj is None:
            kwargs["form"] = TransactionCreationForm
        return super().get_form(request, obj, change, **kwargs)

    def get_fields(
        self, request: HttpRequest, obj: Transaction | None = None
    ) -> list[str]:
        """Entry fields, in typing order, on the add page; every field on the detail page."""
        if obj is None:
            return list(self.add_fields)
        return super().get_fields(request, obj)

    def get_readonly_fields(
        self, request: HttpRequest, obj: Transaction | None = None
    ) -> list[str]:
        """Show on the detail page what the default form leaves out (no M2M through a custom table)."""
        if obj is None:
            return []
        return ["members_display", "created_at"]

    def save_model(
        self, request: HttpRequest, obj: Transaction, form: ModelForm, change: bool
    ) -> None:
        """Record the entry through ``create_transaction``, never through ``obj.save()``.

        The admin keeps using ``obj`` afterwards (history entry, success message,
        redirect): it takes the state of the row the service inserted, so it
        points to the real ledger row.
        """
        data = form.cleaned_data
        tx = create_transaction(
            account=data["account"],
            transaction_type=data["transaction_type"],
            amount=data["entered_amount"],
            date=data["date"],
            label=data["label"],
            period=data["period"],
            category=data["category"],
            income_type=data["income_type"],
            members=data["concerned_members"],
            notes=data["notes"],
        )
        obj.__dict__.update(tx.__dict__)

    def has_change_permission(
        self, request: HttpRequest, obj: Transaction | None = None
    ) -> bool:
        """The ledger is immutable: the detail page is read-only, a POST is refused."""
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: Transaction | None = None
    ) -> bool:
        """The ledger is immutable: no delete button, bulk action or delete page."""
        return False

    def has_attach_permission(self, request: HttpRequest) -> bool:
        """Attaching uploads a document to the vault and links it to the ledger."""
        return request.user.has_perm("documents.add_document") and request.user.has_perm(
            "budget.add_transaction"
        )

    def get_list_display(self, request: HttpRequest) -> list[str]:
        """Add the receipts column, with the attach link only for users allowed to attach.

        Chosen per request: a display method cannot see the request, and the
        ModelAdmin instance is shared by every user, so nothing is stored on it.
        """
        if self.has_attach_permission(request):
            return [*self.list_display, "documents_attach_display"]
        return [*self.list_display, "documents_display"]

    def get_urls(self) -> list[URLPattern]:
        """Add the custom pages before the default URLs, whose patterns would catch them."""
        custom = [
            path(
                "internal-transfer/",
                self.admin_site.admin_view(self.internal_transfer_view),
                name="budget_transaction_internal_transfer",
            ),
            path(
                "<int:object_id>/attach-document/",
                self.admin_site.admin_view(self.attach_document_view),
                name="budget_transaction_attach_document",
            ),
        ]
        return [*custom, *super().get_urls()]

    def internal_transfer_view(self, request: HttpRequest) -> HttpResponse:
        """Record an internal transfer: both legs written together by ``create_internal_transfer``.

        Writing to the ledger takes the right to add transactions. A service
        error is shown above the form by its messages only: a model validation
        error may name a field this form does not have (``period``), which
        ``add_error`` would refuse.
        """
        if not self.has_add_permission(request):
            raise PermissionDenied
        form = InternalTransferForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            try:
                debit, credit = create_internal_transfer(
                    source_account=data["source_account"],
                    destination_account=data["destination_account"],
                    amount=data["amount"],
                    date=data["date"],
                    label=data["label"],
                    notes=data["notes"],
                )
            except ValidationError as error:
                form.add_error(None, error.messages)
            else:
                self.message_user(
                    request,
                    f"Virement de {euros(data['amount'])} enregistré : "
                    f"{debit.account} → {credit.account}.",
                    messages.SUCCESS,
                )
                return redirect("admin:budget_transaction_changelist")
        context = {
            **self.admin_site.each_context(request),
            "title": "Nouveau virement interne",
            "opts": self.opts,
            "form": form,
            "changelist_url": reverse("admin:budget_transaction_changelist"),
        }
        return TemplateResponse(
            request, "admin/budget/transaction/internal_transfer.html", context
        )

    def attach_document_view(self, request: HttpRequest, object_id: int) -> HttpResponse:
        """Upload a receipt and link it to the transaction, which stays unchanged.

        Title and period are prefilled from the transaction. A service error
        (``ValidationError``) is shown in the form, next to its field.
        """
        if not self.has_attach_permission(request):
            raise PermissionDenied
        tx = get_object_or_404(Transaction, pk=object_id)
        form = TransactionDocumentForm(
            request.POST or None,
            request.FILES or None,
            initial={"title": tx.label, "period": tx.period},
        )
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            try:
                document = attach_new_document(
                    tx,
                    title=data["title"],
                    file=data["file"],
                    uploaded_by=request.user,
                    period=data["period"],
                    notes=data["notes"],
                    tags=data["tags"],
                )
            except ValidationError as error:
                form.add_error(None, error)
            else:
                self.message_user(
                    request,
                    f"Justificatif « {document.title} » joint à l'opération {tx}.",
                    messages.SUCCESS,
                )
                return redirect("admin:budget_transaction_changelist")
        context = {
            **self.admin_site.each_context(request),
            "title": "Joindre un justificatif",
            "opts": self.opts,
            "transaction": tx,
            "form": form,
            "changelist_url": reverse("admin:budget_transaction_changelist"),
        }
        return TemplateResponse(
            request, "admin/budget/transaction/attach_document.html", context
        )

    @display(description="Montant", ordering="amount")
    def amount_display(self, tx: Transaction) -> str:
        """Signed amount: positive = credit on the account, negative = debit."""
        return euros(tx.amount)

    @display(description="Solde après opération")
    def running_balance_display(self, tx: Transaction) -> str:
        """Balance of the account right after this row, whatever the active filters."""
        return euros(tx.running_balance)

    @display(description="État", label={"reversed": "warning"})
    def status_display(self, tx: Transaction) -> tuple[str, str] | str:
        """Badge on a cancelled row; a dash otherwise."""
        if tx.is_reversed:
            return ("reversed", "Annulée")
        return ""

    @staticmethod
    def _document_links(tx: Transaction) -> SafeString:
        """Links to the receipts of the row in the document vault, one per line."""
        return format_html_join(
            mark_safe("<br>"),
            '<a href="{}">{}</a>',
            (
                (reverse("admin:documents_document_change", args=[document.pk]), document.title)
                for document in tx.documents.all()
            ),
        )

    @display(description="Justificatifs")
    def documents_display(self, tx: Transaction) -> SafeString | str:
        """Receipts of the row; a dash if none."""
        return self._document_links(tx) or "—"

    @display(description="Justificatifs")
    def documents_attach_display(self, tx: Transaction) -> SafeString:
        """Receipts of the row, then the link to attach a new one."""
        attach = format_html(
            '<a href="{}">+ Joindre un justificatif</a>',
            reverse("admin:budget_transaction_attach_document", args=[tx.pk]),
        )
        links = self._document_links(tx)
        return format_html("{}<br>{}", links, attach) if links else attach

    @display(description="Membres concernés")
    def members_display(self, tx: Transaction) -> str:
        """Members written once at creation (``TransactionMember``)."""
        return ", ".join(str(member) for member in tx.members.all()) or "—"

    @admin.action(description="Annuler par contre-passation", permissions=["add"])
    def reverse_selected(
        self, request: HttpRequest, queryset: QuerySet[Transaction]
    ) -> None:
        """Cancel each selected row by a reversal dated today (``reverse_transaction``).

        Each cancellation is its own transaction: a refused one (already
        reversed, a reversal itself) is reported as an error without stopping
        the others. Both legs of a transfer are reversed by one call; when both
        are selected, the second is skipped instead of reported as already
        reversed.
        """
        seen_groups: set[uuid.UUID] = set()
        created = 0
        for tx in queryset.order_by("date", "id"):
            if tx.transfer_group_id is not None:
                if tx.transfer_group_id in seen_groups:
                    continue
                seen_groups.add(tx.transfer_group_id)
            try:
                reversals = reverse_transaction(tx)
            except ValidationError as error:
                logger.warning("Reversal of transaction %s refused: %s", tx.pk, error.messages)
                self.message_user(
                    request, f"{tx} : {' '.join(error.messages)}", messages.ERROR
                )
            else:
                created += len(reversals)
        if created:
            self.message_user(
                request, f"{created} contre-passation(s) créée(s).", messages.SUCCESS
            )
