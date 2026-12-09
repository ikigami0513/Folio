"""Context of the dashboard's Finances part (docs/SPEC.md section 5.1).

Built through ``RequestFactory``: the context is tested without rendering a
page (the template comes with its own tests through the test client).
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser, Permission
from django.test import RequestFactory, SimpleTestCase

from budget.dashboard import (
    BudgetDashboard,
    dashboard_period,
    get_budget_dashboard_context,
    shift_period,
)
from budget.models import BankAccount, TransactionType
from budget.services.recurring import current_period, pay_recurring_expense
from budget.services.transactions import create_opening_balance, create_transaction
from budget.tests.factories import make_account, make_member, make_recurring_expense
from budget.tests.test_balances import BalanceAssertions

PERIOD = "2026-12"
DAY = date(2026, 12, 1)
User = get_user_model()


class DashboardPeriodTests(SimpleTestCase):
    def test_missing_period_is_current_month(self) -> None:
        for raw in (None, ""):
            with self.subTest(raw=raw):
                self.assertEqual(dashboard_period(raw), (current_period(), False))

    def test_valid_period_is_kept(self) -> None:
        self.assertEqual(dashboard_period("2026-11"), ("2026-11", False))

    def test_malformed_period_falls_back_on_current_month(self) -> None:
        for raw in ("2026-13", "2026-1", "novembre", "2026-11-01"):
            with self.subTest(raw=raw):
                self.assertEqual(dashboard_period(raw), (current_period(), True))

    def test_shift_period_crosses_years(self) -> None:
        self.assertEqual(shift_period("2026-12", 1), "2027-01")
        self.assertEqual(shift_period("2026-01", -1), "2025-12")
        self.assertEqual(shift_period("2026-06", 0), "2026-06")


class BudgetDashboardContextTests(BalanceAssertions):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin_user = User.objects.create_superuser(
            username="admin", password="mot-de-passe-fictif"
        )

    def _dashboard(self, user: AbstractUser | None = None, **params: str) -> BudgetDashboard:
        request = RequestFactory().get("/admin/", params)
        request.user = user or self.admin_user
        return get_budget_dashboard_context(request)["budget_dashboard"]

    def test_empty_database(self) -> None:
        dashboard = self._dashboard()
        self.assertEqual(dashboard.period, current_period())
        self.assertFalse(dashboard.invalid_period)
        self.assertEqual(
            (dashboard.accounts, dashboard.charges, dashboard.alerts, dashboard.members),
            ((), (), (), ()),
        )
        self.assertCents(dashboard.current_total, "0.00")
        self.assertCents(dashboard.savings_total, "0.00")
        self.assertCents(dashboard.breakdown.income_total, "0.00")

    def test_requested_period_drives_every_figure(self) -> None:
        dashboard = self._dashboard(period="2026-11")
        self.assertEqual(dashboard.period, "2026-11")
        self.assertEqual(dashboard.breakdown.period, "2026-11")
        self.assertEqual((dashboard.previous_period, dashboard.next_period), ("2026-10", "2026-12"))

    def test_malformed_period_is_flagged(self) -> None:
        dashboard = self._dashboard(period="2026-13")
        self.assertEqual(dashboard.period, current_period())
        self.assertTrue(dashboard.invalid_period)

    def test_alerts_and_member_shares(self) -> None:
        alice, bob = make_member("alice", "Alice"), make_member("bob", "Bob")
        joint = make_account(name="Joint", account_type=BankAccount.AccountType.JOINT)
        salary = make_account(name="Courant")
        create_opening_balance(account=joint, amount=Decimal("100.00"), date=DAY)
        for member, amount in ((alice, "3000.00"), (bob, "1000.00")):
            create_transaction(
                account=salary,
                transaction_type=TransactionType.INCOME,
                amount=Decimal(amount),
                date=DAY,
                label="Salaire fictif",
                members=[member],
            )
        make_recurring_expense(joint, [alice, bob])

        dashboard = self._dashboard(period=PERIOD)

        self.assertEqual(dashboard.members, (alice, bob))
        self.assertEqual([alert.account for alert in dashboard.alerts], [joint])
        self.assertCents(dashboard.alerts[0].shortfall, "500.00")
        rows = {row.status.account: row for row in dashboard.accounts}
        self.assertEqual([str(s) for s in rows[joint].member_shares], ["450.00", "150.00"])
        self.assertEqual([str(s) for s in rows[salary].member_shares], ["0.00", "0.00"])

    def test_current_and_savings_totals_of_active_accounts(self) -> None:
        for account_type, amount, is_active in (
            (BankAccount.AccountType.CHECKING, "1200.50", True),
            (BankAccount.AccountType.JOINT, "300.00", True),
            (BankAccount.AccountType.SAVINGS, "5000.00", True),
            (BankAccount.AccountType.INVESTMENT, "2500.25", True),
            (BankAccount.AccountType.CHECKING, "999.00", False),
        ):
            account = make_account(name=f"{account_type} {is_active}", account_type=account_type)
            create_opening_balance(account=account, amount=Decimal(amount), date=DAY)
            if not is_active:
                account.is_active = False
                account.save()

        dashboard = self._dashboard(period=PERIOD)

        self.assertCents(dashboard.current_total, "1500.50")
        self.assertCents(dashboard.savings_total, "7500.25")

    def test_charges_of_the_period_with_status(self) -> None:
        account = make_account()
        rent = make_recurring_expense(account, day_of_month=5)
        power = make_recurring_expense(account, label="Électricité fictive", day_of_month=20)
        make_recurring_expense(account, label="Ancienne charge", is_active=False)
        pay_recurring_expense(rent, period=PERIOD)

        dashboard = self._dashboard(period=PERIOD)

        self.assertEqual(
            [(charge, charge.is_paid) for charge in dashboard.charges],
            [(rent, True), (power, False)],
        )

    def test_hidden_without_ledger_permission(self) -> None:
        user = User.objects.create_user(username="invite", is_staff=True)
        request = RequestFactory().get("/admin/")
        request.user = user
        self.assertEqual(get_budget_dashboard_context(request), {})

    def test_pay_button_requires_add_transaction(self) -> None:
        user = User.objects.create_user(username="lecteur", is_staff=True)
        user.user_permissions.add(Permission.objects.get(codename="view_transaction"))
        user = User.objects.get(pk=user.pk)  # fresh instance: the permission cache is empty
        self.assertFalse(self._dashboard(user).can_pay)
        self.assertTrue(self._dashboard().can_pay)
