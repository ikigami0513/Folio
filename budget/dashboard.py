"""Finances part of the admin dashboard (docs/SPEC.md section 5.1).

``get_budget_dashboard_context(request)`` gathers every figure the dashboard
shows for the period asked in the URL (``?period=YYYY-MM``). It only reads the
services of ``budget/services/``: no business rule is restated here and nothing
is written (the "Marquer comme payé" button posts to a view of the admin).
``config/dashboard.py`` assembles it with the other apps' parts
(docs/ARCHITECTURE_MASTER.md section 9).
"""
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.http import HttpRequest

from budget.models import BankAccount, HouseholdMember, RecurringExpense
from budget.services.analytics import HouseholdBreakdown, household_breakdown
from budget.services.balances import AccountProvisioning, provisioning_by_account
from budget.services.recurring import active_recurring_expenses, current_period
from common.validators import validate_period

logger = logging.getLogger(__name__)

ZERO = Decimal("0.00")
SAVINGS_TYPES = frozenset(
    {BankAccount.AccountType.SAVINGS, BankAccount.AccountType.INVESTMENT}
)


def dashboard_period(raw: str | None) -> tuple[str, bool]:
    """Return the period to show, and whether the requested one was refused.

    Missing: the current month. Malformed (``2026-13``, free text): the current
    month too, flagged so the page can say so. The dashboard is the admin's
    home page: it must always open, never answer an error page.
    """
    if not raw:
        return current_period(), False
    try:
        validate_period(raw)
    except ValidationError:
        logger.info("Dashboard period %r refused, current month shown", raw)
        return current_period(), True
    return raw, False


def shift_period(period: str, months: int) -> str:
    """Return the valid period ``months`` months after ``period`` (before if negative)."""
    index = int(period[:4]) * 12 + int(period[5:]) - 1 + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


@dataclass(frozen=True)
class AccountRow:
    """One line of "État des comptes & Approvisionnement".

    A template cannot look a dictionary up by an object key, so each member's
    fixed share is listed in the order of ``BudgetDashboard.members``.
    """

    status: AccountProvisioning
    member_shares: tuple[Decimal, ...]


@dataclass(frozen=True)
class BudgetDashboard:
    """Everything the Finances part of the dashboard shows for one period.

    Only what the services returned is stored; alerts, totals and the
    neighbouring periods are derived, so they can never disagree with it.
    """

    period: str
    invalid_period: bool
    accounts: tuple[AccountRow, ...]
    charges: tuple[RecurringExpense, ...]
    breakdown: HouseholdBreakdown
    can_pay: bool

    @property
    def previous_period(self) -> str:
        return shift_period(self.period, -1)

    @property
    def next_period(self) -> str:
        return shift_period(self.period, 1)

    @property
    def members(self) -> tuple[HouseholdMember, ...]:
        """Active members, in the order of every per-member column."""
        return tuple(line.member for line in self.breakdown.members)

    @property
    def alerts(self) -> tuple[AccountProvisioning, ...]:
        """Accounts whose balance does not cover their remaining fixed charges."""
        return tuple(row.status for row in self.accounts if row.status.has_warning)

    @property
    def current_total(self) -> Decimal:
        """Current balances of the checking and joint accounts."""
        return sum(
            (row.status.current_balance for row in self.accounts
             if row.status.account.account_type not in SAVINGS_TYPES),
            ZERO,
        )

    @property
    def savings_total(self) -> Decimal:
        """Current balances of the savings and investment accounts, shown apart."""
        return sum(
            (row.status.current_balance for row in self.accounts
             if row.status.account.account_type in SAVINGS_TYPES),
            ZERO,
        )


def _can_view_ledger(request: HttpRequest) -> bool:
    """Same rule as the sidebar entry "Transactions": view or change permission."""
    user = request.user
    return user.has_perm("budget.view_transaction") or user.has_perm(
        "budget.change_transaction"
    )


def get_budget_dashboard_context(request: HttpRequest) -> dict[str, Any]:
    """Return ``{"budget_dashboard": BudgetDashboard}``, or ``{}`` if the user may not see it.

    The household's figures are shown to users who may open the ledger; the
    pay button only to those who may add a transaction (paying inserts one).
    The prorata is computed twice (accounts, breakdown): a few small queries
    for a household, against reshaping two services for one page.
    """
    if not _can_view_ledger(request):
        return {}
    period, invalid = dashboard_period(request.GET.get("period"))
    breakdown = household_breakdown(period)
    members = [line.member for line in breakdown.members]
    accounts = tuple(
        AccountRow(
            status=status,
            member_shares=tuple(
                status.member_fixed_share.get(member, ZERO) for member in members
            ),
        )
        for status in provisioning_by_account(period)
    )
    charges = tuple(
        active_recurring_expenses(period).select_related("account", "category")
    )
    return {
        "budget_dashboard": BudgetDashboard(
            period=period,
            invalid_period=invalid,
            accounts=accounts,
            charges=charges,
            breakdown=breakdown,
            can_pay=request.user.has_perm("budget.add_transaction"),
        )
    }
