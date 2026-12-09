"""Household ledger: reference data (members, categories, accounts, fixed charges)
and the append-only ``Transaction`` ledger with its member and document links.

No model stores a balance: money only moves through ``Transaction``, so every
balance is computed from the ledger.

Retiring an item means setting ``is_active=False`` (or an ``end_date``) rather
than deleting it: the ledger references these rows, and every foreign key to or
from the ledger is ``on_delete=PROTECT``, so such a deletion is refused.
"""
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from common.validators import validate_period

AMOUNT_NOT_POSITIVE_MESSAGE = "Le montant doit être strictement positif."
DAY_OF_MONTH_RANGE_MESSAGE = "Le jour de prélèvement doit être compris entre 1 et 31."
DATE_ORDER_MESSAGE = "La date de début doit être antérieure ou égale à la date de fin."

TRANSACTION_IMMUTABLE_MESSAGE = (
    "Une transaction enregistrée ne peut être ni modifiée ni supprimée : "
    "corrigez-la par une contre-passation."
)
TRANSACTION_BULK_CREATE_MESSAGE = (
    "Les transactions s'enregistrent une par une, pour être toutes validées."
)
TRANSACTION_MEMBERS_LOCKED_MESSAGE = (
    "Les membres d'une transaction sont fixés en une seule fois, à sa création, "
    "et ne peuvent plus changer ensuite."
)
TRANSACTION_DOCUMENTS_LOCKED_MESSAGE = (
    "Un justificatif rattaché à une transaction ne peut plus en être détaché ; "
    "un rattachement erroné reste visible."
)
INCOME_NOT_POSITIVE_MESSAGE = "Un revenu doit avoir un montant strictement positif."
EXPENSE_NOT_NEGATIVE_MESSAGE = "Une dépense doit avoir un montant strictement négatif."
TRANSFER_ZERO_MESSAGE = "Un virement interne ne peut pas avoir un montant nul."
REVERSAL_TARGET_MISSING_MESSAGE = (
    "Une contre-passation doit désigner la transaction qu'elle annule."
)
REVERSAL_TARGET_UNEXPECTED_MESSAGE = (
    "Seule une contre-passation peut désigner une transaction annulée."
)
REVERSAL_ACCOUNT_MESSAGE = (
    "Une contre-passation doit porter sur le même compte que la transaction annulée."
)
REVERSAL_PERIOD_MESSAGE = (
    "Une contre-passation doit porter sur la même période que la transaction annulée."
)
REVERSAL_AMOUNT_MESSAGE = (
    "Le montant d'une contre-passation doit être l'opposé exact de celui de la "
    "transaction annulée."
)

class HouseholdMember(models.Model):
    """A person of the household, linked to exactly one login account.

    There is deliberately no ``name`` field: the display name comes from the user,
    so it is never stored twice and cannot drift.

    ``user`` is ``PROTECT``: deleting a login account must never cascade into the
    household profile, and from there into the ledger. A member who leaves is
    deactivated (``is_active=False``), never deleted.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="household_member",
        verbose_name="utilisateur",
    )
    is_active = models.BooleanField("actif", default=True)
    documents = models.ManyToManyField(
        "documents.Document",
        blank=True,
        related_name="household_members",
        verbose_name="documents",
        help_text="Fiches de paie, avis d'imposition, contrats…",
    )

    class Meta:
        verbose_name = "membre du foyer"
        verbose_name_plural = "membres du foyer"
        ordering = ["user__first_name", "user__username"]

    def __str__(self) -> str:
        return str(self.user)


class ExpenseCategory(models.Model):
    """Grouping of expenses (housing, groceries...) shared by fixed charges and transactions."""

    name = models.CharField("nom", max_length=100, unique=True)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "catégorie de dépense"
        verbose_name_plural = "catégories de dépense"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class IncomeType(models.Model):
    """Kind of income (salary, allowance...) used to label income transactions."""

    name = models.CharField("nom", max_length=100, unique=True)
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "type de revenu"
        verbose_name_plural = "types de revenu"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class BankAccount(models.Model):
    """A bank account of the household.

    No balance field on purpose: the balance is always the sum of the account's
    transactions, so it can never disagree with the ledger.
    """

    class AccountType(models.TextChoices):
        CHECKING = "CHECKING", "Compte courant"
        JOINT = "JOINT", "Compte joint"
        SAVINGS = "SAVINGS", "Épargne"
        INVESTMENT = "INVESTMENT", "Investissement"

    bank_name = models.CharField("banque", max_length=100)
    name = models.CharField("nom du compte", max_length=100)
    account_type = models.CharField(
        "type de compte", max_length=20, choices=AccountType.choices
    )
    owners = models.ManyToManyField(
        HouseholdMember, related_name="bank_accounts", verbose_name="titulaires"
    )
    documents = models.ManyToManyField(
        "documents.Document",
        blank=True,
        related_name="bank_accounts",
        verbose_name="documents",
        help_text="Relevés, RIB, attestations d'épargne…",
    )
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        verbose_name = "compte bancaire"
        verbose_name_plural = "comptes bancaires"
        ordering = ["bank_name", "name"]

    def __str__(self) -> str:
        return f"{self.bank_name} - {self.name}"


class RecurringExpense(models.Model):
    """Catalogue entry for a monthly fixed charge (rent, insurance, subscription...).

    ``amount`` is the usual monthly amount, stored positive: the sign is applied
    when the charge is paid and turned into an ``EXPENSE_FIXED`` transaction.
    Each rule is checked twice: by field validators (clear error in admin forms)
    and by database CHECK constraints (also guards ``objects.create()``, which
    never calls ``full_clean()``).
    """

    label = models.CharField("libellé", max_length=200)
    amount = models.DecimalField(
        "montant mensuel",
        max_digits=10,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.01"), message=AMOUNT_NOT_POSITIVE_MESSAGE)
        ],
        help_text="Montant habituel, saisi en positif (ex. 600,00).",
    )
    category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.PROTECT,
        related_name="recurring_expenses",
        verbose_name="catégorie",
    )
    day_of_month = models.PositiveSmallIntegerField(
        "jour de prélèvement",
        validators=[
            MinValueValidator(1, message=DAY_OF_MONTH_RANGE_MESSAGE),
            MaxValueValidator(31, message=DAY_OF_MONTH_RANGE_MESSAGE),
        ],
        help_text="Jour habituel du prélèvement, de 1 à 31.",
    )
    members = models.ManyToManyField(
        HouseholdMember,
        related_name="recurring_expenses",
        verbose_name="membres concernés",
    )
    account = models.ForeignKey(
        BankAccount,
        on_delete=models.PROTECT,
        related_name="recurring_expenses",
        verbose_name="compte prélevé",
    )
    start_date = models.DateField("date de début", null=True, blank=True)
    end_date = models.DateField(
        "date de fin",
        null=True,
        blank=True,
        help_text="Laisser vide si la charge n'a pas de fin prévue.",
    )
    is_active = models.BooleanField("active", default=True)
    notes = models.TextField("notes", blank=True)

    class Meta:
        verbose_name = "charge fixe"
        verbose_name_plural = "charges fixes"
        ordering = ["day_of_month", "label"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="recurringexpense_amount_positive",
                violation_error_message=AMOUNT_NOT_POSITIVE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=Q(day_of_month__gte=1, day_of_month__lte=31),
                name="recurringexpense_day_of_month_range",
                violation_error_message=DAY_OF_MONTH_RANGE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=(
                    Q(start_date__isnull=True)
                    | Q(end_date__isnull=True)
                    | Q(start_date__lte=F("end_date"))
                ),
                name="recurringexpense_start_before_end",
                violation_error_message=DATE_ORDER_MESSAGE,
            ),
        ]

    def __str__(self) -> str:
        return self.label


class TransactionType(models.TextChoices):
    """Kinds of ledger rows; the sign rule of each kind is a CHECK constraint."""

    OPENING_BALANCE = "OPENING_BALANCE", "Solde initial"
    INCOME = "INCOME", "Revenu"
    EXPENSE_FIXED = "EXPENSE_FIXED", "Dépense fixe"
    EXPENSE_VARIABLE = "EXPENSE_VARIABLE", "Dépense variable"
    INTERNAL_TRANSFER = "INTERNAL_TRANSFER", "Virement interne"
    REVERSAL = "REVERSAL", "Contre-passation"


class TransactionQuerySet(models.QuerySet["Transaction"]):
    """Queryset of the ledger: refuses the bulk writes that bypass ``save()``.

    ``update()`` and ``delete()`` run one SQL statement without loading the rows,
    so the guards of ``Transaction.save()`` / ``delete()`` never see them.
    ``bulk_update()`` calls ``update()`` and is covered too. ``bulk_create()``
    only inserts, but skips ``save()`` and thus the validation of each row.
    """

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(TRANSACTION_IMMUTABLE_MESSAGE)

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(TRANSACTION_IMMUTABLE_MESSAGE)

    def bulk_create(self, objs: Any, *args: Any, **kwargs: Any) -> list["Transaction"]:
        raise ValidationError(TRANSACTION_BULK_CREATE_MESSAGE)


class Transaction(models.Model):
    """One real movement of money on one account: the only source of balances.

    The ledger is append-only. A row is fully validated when inserted (``save()``
    runs ``full_clean()``, so ``objects.create()`` is checked too) and can never
    be changed or deleted afterwards, by any path: instance methods, querysets
    (``TransactionQuerySet``, also the base manager), member and document links
    (``TransactionMember``, ``TransactionDocument``), and the ``on_delete`` of
    every foreign key to or from this table (all ``PROTECT``: Django applies CASCADE / SET_NULL with raw SQL
    that no queryset guard would see). A mistake is corrected by a ``REVERSAL``
    row, created by ``reverse_transaction()`` in the services.

    ``amount`` is signed from the account's point of view: positive = credit,
    negative = debit. Sign rules per type are CHECK constraints, which
    ``full_clean()`` also evaluates; rules comparing a reversal with the row it
    cancels need a second row and live in ``clean()``.
    """

    # Exposed as Transaction.TransactionType, like BankAccount.AccountType. The
    # enum is defined at module level because Meta.constraints needs it, and a
    # nested Meta class cannot see names defined in the model's class body.
    TransactionType = TransactionType

    date = models.DateField("date", help_text="Date bancaire réelle de l'opération.")
    period = models.CharField(
        "période",
        max_length=7,
        blank=True,
        db_index=True,
        validators=[validate_period],
        help_text=(
            "Mois d'imputation au format AAAA-MM ; laissée vide, elle est "
            "déduite de la date."
        ),
    )
    label = models.CharField("libellé", max_length=200)
    amount = models.DecimalField(
        "montant",
        max_digits=10,
        decimal_places=2,
        help_text="Positif : crédit sur le compte ; négatif : débit.",
    )
    transaction_type = models.CharField(
        "type", max_length=20, choices=TransactionType.choices
    )
    account = models.ForeignKey(
        BankAccount,
        on_delete=models.PROTECT,
        related_name="transactions",
        verbose_name="compte",
    )
    category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name="catégorie",
    )
    income_type = models.ForeignKey(
        IncomeType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name="type de revenu",
    )
    members = models.ManyToManyField(
        HouseholdMember,
        through="TransactionMember",
        blank=True,
        related_name="transactions",
        verbose_name="membres concernés",
    )
    recurring_expense = models.ForeignKey(
        RecurringExpense,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name="charge fixe",
    )
    transfer_group_id = models.UUIDField(
        "groupe de virement", null=True, blank=True, db_index=True
    )
    reversed_transaction = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reversal",
        verbose_name="transaction annulée",
    )
    documents = models.ManyToManyField(
        "documents.Document",
        through="TransactionDocument",
        blank=True,
        related_name="transactions",
        verbose_name="justificatifs",
    )
    notes = models.TextField("notes", blank=True)
    created_at = models.DateTimeField("enregistrée le", auto_now_add=True)

    objects = TransactionQuerySet.as_manager()

    class Meta:
        verbose_name = "transaction"
        verbose_name_plural = "transactions"
        ordering = ["date", "id"]
        base_manager_name = "objects"
        constraints = [
            models.CheckConstraint(
                condition=(
                    ~Q(transaction_type=TransactionType.INCOME)
                    | Q(amount__gt=Decimal("0.00"))
                ),
                name="transaction_income_positive",
                violation_error_message=INCOME_NOT_POSITIVE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(
                        transaction_type__in=[
                            TransactionType.EXPENSE_FIXED,
                            TransactionType.EXPENSE_VARIABLE,
                        ]
                    )
                    | Q(amount__lt=Decimal("0.00"))
                ),
                name="transaction_expense_negative",
                violation_error_message=EXPENSE_NOT_NEGATIVE_MESSAGE,
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(transaction_type=TransactionType.INTERNAL_TRANSFER)
                    | ~Q(amount=Decimal("0.00"))
                ),
                name="transaction_transfer_not_zero",
                violation_error_message=TRANSFER_ZERO_MESSAGE,
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(transaction_type=TransactionType.REVERSAL)
                    | Q(reversed_transaction__isnull=False)
                ),
                name="transaction_reversal_has_target",
                violation_error_message=REVERSAL_TARGET_MISSING_MESSAGE,
            ),
            models.CheckConstraint(
                condition=(
                    Q(transaction_type=TransactionType.REVERSAL)
                    | Q(reversed_transaction__isnull=True)
                ),
                name="transaction_target_only_on_reversal",
                violation_error_message=REVERSAL_TARGET_UNEXPECTED_MESSAGE,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.date:%d/%m/%Y} - {self.label} ({self.amount} €)"

    def clean(self) -> None:
        """Derive the period from the date, then check a reversal against its original."""
        super().clean()
        if not self.period and self.date is not None:
            self.period = self.date.strftime("%Y-%m")
        if (
            self.transaction_type == TransactionType.REVERSAL
            and self.reversed_transaction_id is not None
        ):
            self._check_reversal_matches_original()

    def _check_reversal_matches_original(self) -> None:
        """A reversal must cancel its original exactly: same account and period, opposite amount."""
        original = Transaction.objects.filter(pk=self.reversed_transaction_id).first()
        if original is None:  # Unknown id: already reported by the field validation.
            return
        errors: dict[str, str] = {}
        if self.account_id != original.account_id:
            errors["account"] = REVERSAL_ACCOUNT_MESSAGE
        if self.period != original.period:
            errors["period"] = REVERSAL_PERIOD_MESSAGE
        if self.amount is not None and self.amount != -original.amount:
            errors["amount"] = REVERSAL_AMOUNT_MESSAGE
        if errors:
            raise ValidationError(errors)

    def save(self, **kwargs: Any) -> None:
        """Insert a fully validated row; refuse any write to a row already stored.

        ``force_insert`` stops Django from trying an UPDATE first: an unsaved
        instance carrying the pk of an existing row could otherwise overwrite it.
        """
        if not self._state.adding:
            raise ValidationError(TRANSACTION_IMMUTABLE_MESSAGE)
        self.full_clean()
        kwargs["force_insert"] = True
        super().save(**kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(TRANSACTION_IMMUTABLE_MESSAGE)


def _ensure_members_not_set(transaction_ids: set[int]) -> None:
    """Refuse to add member links to a transaction that already has some."""
    if TransactionMember.objects.filter(transaction_id__in=transaction_ids).exists():
        raise ValidationError(TRANSACTION_MEMBERS_LOCKED_MESSAGE)


class TransactionMemberQuerySet(models.QuerySet["TransactionMember"]):
    """Queryset of the member links: inserted once, never updated nor deleted.

    The many-to-many manager deletes links through this queryset (``remove()``,
    ``clear()``, ``set()``) and inserts them with ``bulk_create()`` (``add()``,
    from either side): guarding these methods guards every path of
    ``Transaction.members`` and ``HouseholdMember.transactions``.
    """

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(TRANSACTION_MEMBERS_LOCKED_MESSAGE)

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(TRANSACTION_MEMBERS_LOCKED_MESSAGE)

    def bulk_create(
        self, objs: Any, *args: Any, **kwargs: Any
    ) -> list["TransactionMember"]:
        objs = list(objs)
        _ensure_members_not_set({obj.transaction_id for obj in objs})
        return super().bulk_create(objs, *args, **kwargs)


class TransactionMember(models.Model):
    """Link between a transaction and a member it concerns (``Transaction.members``).

    Explicit instead of the table Django would create, for two reasons. Its
    foreign keys can be ``PROTECT``: with the automatic table, deleting a
    ``HouseholdMember`` silently deletes its links and rewrites past
    transactions. And its queryset can be guarded: the member set of a
    transaction is written once, in one call, then frozen like the row itself.
    Accepted gap: a transaction created without members can still receive them
    once; no screen offers it, since transactions are never editable.
    """

    transaction = models.ForeignKey(
        Transaction,
        on_delete=models.PROTECT,
        related_name="member_links",
        verbose_name="transaction",
    )
    member = models.ForeignKey(
        HouseholdMember,
        on_delete=models.PROTECT,
        related_name="transaction_links",
        verbose_name="membre",
    )

    objects = TransactionMemberQuerySet.as_manager()

    class Meta:
        verbose_name = "membre d'une transaction"
        verbose_name_plural = "membres des transactions"
        base_manager_name = "objects"
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "member"], name="transactionmember_unique_link"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.transaction} - {self.member}"

    def save(self, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError(TRANSACTION_MEMBERS_LOCKED_MESSAGE)
        _ensure_members_not_set({self.transaction_id})
        kwargs["force_insert"] = True
        super().save(**kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(TRANSACTION_MEMBERS_LOCKED_MESSAGE)


class TransactionDocumentQuerySet(models.QuerySet["TransactionDocument"]):
    """Queryset of the receipt links: inserted at any time, never updated nor deleted.

    The many-to-many manager deletes links through this queryset (``remove()``,
    ``clear()``, ``set()`` with a removal), so guarding ``update()`` / ``delete()``
    guards every path of ``Transaction.documents`` and ``Document.transactions``.
    Unlike member links, inserts stay open: receipts arrive after the payment.
    """

    def update(self, **kwargs: Any) -> int:
        raise ValidationError(TRANSACTION_DOCUMENTS_LOCKED_MESSAGE)

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValidationError(TRANSACTION_DOCUMENTS_LOCKED_MESSAGE)


class TransactionDocument(models.Model):
    """Link between a transaction and a receipt of the vault (``Transaction.documents``).

    Explicit instead of the table Django would create. With the automatic table,
    deleting a ``Document`` silently deletes its links with raw SQL, and
    ``remove()`` detaches a receipt without a trace. Here both keys are
    ``PROTECT`` and the queryset is guarded. Accepted consequences: a receipt
    linked to a transaction can no longer be deleted from the vault, and a wrong
    link stays visible.

    Only links are written here: attaching a receipt never calls
    ``Transaction.save()``, so the ledger row is untouched.
    """

    transaction = models.ForeignKey(
        Transaction,
        on_delete=models.PROTECT,
        related_name="document_links",
        verbose_name="transaction",
    )
    document = models.ForeignKey(
        "documents.Document",
        on_delete=models.PROTECT,
        related_name="transaction_links",
        verbose_name="justificatif",
    )

    objects = TransactionDocumentQuerySet.as_manager()

    class Meta:
        verbose_name = "justificatif d'une transaction"
        verbose_name_plural = "justificatifs des transactions"
        base_manager_name = "objects"
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "document"],
                name="transactiondocument_unique_link",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.transaction} - {self.document}"

    def save(self, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValidationError(TRANSACTION_DOCUMENTS_LOCKED_MESSAGE)
        kwargs["force_insert"] = True
        super().save(**kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(TRANSACTION_DOCUMENTS_LOCKED_MESSAGE)
