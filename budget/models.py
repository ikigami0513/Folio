"""Reference data of the household ledger: members, categories, accounts, fixed charges.

These models change rarely and are edited through the admin. None of them stores
a balance: money only moves through ``Transaction`` (next roadmap step), so every
balance is computed from the ledger.

Retiring an item means setting ``is_active=False`` rather than deleting it: the
ledger will reference these rows, and deleting them must stay impossible
(``on_delete=PROTECT``) or harmless.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

AMOUNT_NOT_POSITIVE_MESSAGE = "Le montant doit être strictement positif."
DAY_OF_MONTH_RANGE_MESSAGE = "Le jour de prélèvement doit être compris entre 1 et 31."
DATE_ORDER_MESSAGE = "La date de début doit être antérieure ou égale à la date de fin."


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

    class Meta:
        verbose_name = "membre du foyer"
        verbose_name_plural = "membres du foyer"
        ordering = ["user__first_name", "user__username"]

    def __str__(self) -> str:
        return self.user.first_name or self.user.username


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
