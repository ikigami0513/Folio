"""Household prorata: each member's share of the incomes (docs/SPEC.md section 4.3).

The prorata splits the fixed charges between members (section 4.4) and tells
each one how much to transfer to a shared account (section 4.5). It is read from
the ledger only, never stored: incomes of the period that are not reversed.
Filtering on the ``INCOME`` type excludes every other type at once (opening
balances, transfer legs, reversals, expenses), so a transfer can never change it.

Amounts are split by ``allocate``, never by multiplying a rounded ratio: each
share is rounded half-up to the cent and the shares always add up to the total.
"""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import QuerySet

from budget.models import HouseholdMember, Transaction, TransactionType
from budget.services.recurring import _resolve_period

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
ONE = Decimal("1")
HUNDRED = Decimal("100.00")


def allocate[K](amount: Decimal, weights: Mapping[K, Decimal]) -> dict[K, Decimal]:
    """Split an amount in proportion to weights, in cents, without losing or adding one.

    Each share is rounded half-up to the cent. Rounding each share alone can miss
    the total by a cent or two (100.01 split 1:1 gives 50.01 + 50.01 = 100.02),
    so the gap goes to the key with the largest weight, the first one in the
    mapping's order on a tie: 50.00 + 50.01. A zero weight always gets ``0.00``.

    An empty mapping returns an empty dict (a household without active member);
    weights adding up to zero or less are a programming error (``ValueError``).
    """
    if not weights:
        return {}
    total_weight = sum(weights.values(), ZERO)
    if total_weight <= 0:
        raise ValueError("allocate() needs weights adding up to more than zero.")
    shares = {
        key: (amount * weight / total_weight).quantize(CENT, rounding=ROUND_HALF_UP)
        if weight
        else ZERO
        for key, weight in weights.items()
    }
    gap = amount - sum(shares.values(), ZERO)
    if gap:
        largest = max(weights, key=weights.__getitem__)
        shares[largest] += gap
    return shares


def _counted_incomes() -> QuerySet[Transaction]:
    """Incomes counted by the prorata: type ``INCOME``, not reversed."""
    return Transaction.objects.filter(
        transaction_type=TransactionType.INCOME, reversal__isnull=True
    )


def active_members() -> list[HouseholdMember]:
    """Active members in a stable order (``pk``), which settles rounding ties."""
    return list(HouseholdMember.objects.filter(is_active=True).order_by("pk"))


def concerned_members(
    members: Iterable[HouseholdMember], household: list[HouseholdMember]
) -> list[HouseholdMember]:
    """Return the members an entry concerns: its active ones, else the whole household.

    ``household`` is the list of active members (``active_members()``): an
    entry's members who left are dropped, and an entry without any active
    member (none entered, or only members who left) concerns everyone. The
    result keeps the household's order, so rounding ties are settled the same
    way everywhere. One rule for incomes, fixed and variable expenses.
    """
    linked = {member.pk for member in members}
    return [member for member in household if member.pk in linked] or household


def member_incomes(period: str | None = None) -> dict[HouseholdMember, Decimal]:
    """Return the income of each active member on a period, in cents.

    An income counts for its active members, split equally between them (a
    shared income); an income without any active member (none entered, or only
    members who left) counts for the whole active household. So every counted
    income is fully shared out, and the incomes add up to the period's total to
    the cent. Members without income are listed with ``0.00``.

    A malformed period raises ``ValidationError``; ``None`` is the current month.
    """
    period = _resolve_period(period)
    household = active_members()
    incomes = {member: ZERO for member in household}
    if not household:
        return incomes
    rows = _counted_incomes().filter(period=period).prefetch_related("members")
    for income in rows:
        earners = concerned_members(income.members.all(), household)
        for member, share in allocate(income.amount, dict.fromkeys(earners, ONE)).items():
            incomes[member] += share
    return incomes


def _last_period_with_income(before: str) -> str | None:
    """Return the latest period before ``before`` with a counted income, or ``None``.

    Periods are ``YYYY-MM`` strings: their text order is their date order, so the
    database compares and sorts them directly.
    """
    return (
        _counted_incomes()
        .filter(period__lt=before)
        .order_by("-period")
        .values_list("period", flat=True)
        .first()
    )


@dataclass(frozen=True)
class HouseholdProrata:
    """The prorata applying to a period, and where it comes from.

    ``weights`` are the members' incomes on ``source_period``: the period
    itself, or the latest earlier period with incomes when the period has none
    yet (the dashboard shows "Prorata basé sur <source_period>"). Without any
    income in the whole ledger, ``source_period`` is ``None`` and every active
    member weighs ``1``: an equal split.
    """

    period: str
    source_period: str | None
    weights: dict[HouseholdMember, Decimal]

    @property
    def is_fallback(self) -> bool:
        """True when the weights come from an earlier period."""
        return self.source_period is not None and self.source_period != self.period

    @property
    def is_equal_split(self) -> bool:
        """True when no income exists up to the period: equal shares."""
        return self.source_period is None

    @property
    def percentages(self) -> dict[HouseholdMember, Decimal]:
        """Each member's share in percent, two decimals, adding up to exactly 100.00."""
        return allocate(HUNDRED, self.weights)

    def split(self, amount: Decimal) -> dict[HouseholdMember, Decimal]:
        """Split an amount between the active members by this prorata, in cents."""
        return allocate(amount, self.weights)


def household_prorata(period: str | None = None) -> HouseholdProrata:
    """Return the prorata of a period, falling back on earlier incomes, then on equal shares.

    A period without income yet (the start of a month) uses the latest earlier
    period with incomes; a later period is never used. Without any income
    before, the split is equal between active members.

    A malformed period raises ``ValidationError``; ``None`` is the current month.
    """
    period = _resolve_period(period)
    incomes = member_incomes(period)
    if any(incomes.values()):
        return HouseholdProrata(period=period, source_period=period, weights=incomes)
    source = _last_period_with_income(period)
    if source is not None:
        return HouseholdProrata(
            period=period, source_period=source, weights=member_incomes(source)
        )
    return HouseholdProrata(
        period=period, source_period=None, weights=dict.fromkeys(incomes, ONE)
    )
