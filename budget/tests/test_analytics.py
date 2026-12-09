"""Axis 5 of docs/SPEC.md section 6, continued: household breakdown (section 4.4).

Fixed expenses (paid and still to pay) are split by the prorata between the
members they concern, variable expenses in equal shares; the remaining to live
is each member's income minus their shares. Every share is in cents and the
shares add up to the totals. Figures are compared as text (``assertCents``).
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from budget.models import HouseholdMember, Transaction, TransactionType
from budget.services.analytics import (
    HouseholdBreakdown,
    fixed_share,
    household_breakdown,
    variable_share,
)
from budget.services.prorata import active_members, household_prorata
from budget.services.recurring import current_period, pay_recurring_expense
from budget.services.transactions import create_transaction, reverse_transaction
from budget.tests.factories import make_account, make_member, make_recurring_expense
from budget.tests.test_balances import BalanceAssertions
from common.validators import PERIOD_FORMAT_MESSAGE

PERIOD = "2026-12"


class BreakdownAssertions(BalanceAssertions):
    def setUp(self) -> None:
        self.alice = make_member("alice", "Alice")
        self.bob = make_member("bob", "Bob")
        self.account = make_account(name="Joint fictif")

    def record(
        self,
        transaction_type: str,
        amount: str,
        *members: HouseholdMember,
        period: str = PERIOD,
    ) -> Transaction:
        """Record a fictitious income or expense (amount entered positive)."""
        return create_transaction(
            account=self.account,
            transaction_type=transaction_type,
            amount=Decimal(amount),
            date=date(2026, 12, 2),
            period=period,
            label="Opération fictive",
            members=members,
        )

    def assertMember(self, breakdown: HouseholdBreakdown, member: HouseholdMember, **expected: str) -> None:
        """Each named figure of the member's line is a Decimal equal to the expected text."""
        line = next(line for line in breakdown.members if line.member == member)
        for name, value in expected.items():
            with self.subTest(member=member.user.username, figure=name):
                self.assertCents(getattr(line, name), value)

    def assertSharesAddUp(self, breakdown: HouseholdBreakdown) -> None:
        """The members' shares add up to the totals, to the cent."""
        lines = breakdown.members
        self.assertEqual(sum(line.fixed_share for line in lines), breakdown.fixed_total)
        self.assertEqual(sum(line.variable_share for line in lines), breakdown.variable_total)
        self.assertEqual(sum(line.income for line in lines), breakdown.income_total)


class ShareFunctionsTests(BreakdownAssertions):
    def test_fixed_share_follows_the_prorata_of_its_members(self) -> None:
        self.record(TransactionType.INCOME, "2000.00", self.alice)
        self.record(TransactionType.INCOME, "1000.00", self.bob)
        prorata = household_prorata(PERIOD)
        cases = [
            ((self.alice, self.bob), "100.01", {"alice": "66.67", "bob": "33.34"}),
            ((), "90.00", {"alice": "60.00", "bob": "30.00"}),
            ((self.bob,), "50.00", {"bob": "50.00"}),
        ]
        for members, amount, expected in cases:
            with self.subTest(members=members, amount=amount):
                shares = fixed_share(Decimal(amount), members, prorata)
                self.assertEqual(
                    {m.user.username: str(v) for m, v in shares.items()}, expected
                )

    def test_fixed_share_without_income_among_its_members_is_equal(self) -> None:
        carol = make_member("carol", "Carol")
        self.record(TransactionType.INCOME, "3000.00", self.alice)
        shares = fixed_share(Decimal("600.00"), [self.bob, carol], household_prorata(PERIOD))
        self.assertEqual(
            {m.user.username: str(v) for m, v in shares.items()},
            {"bob": "300.00", "carol": "300.00"},
        )

    def test_variable_share_is_equal(self) -> None:
        household = active_members()
        cases = [
            ((self.alice, self.bob), "80.00", {"alice": "40.00", "bob": "40.00"}),
            ((), "10.01", {"alice": "5.00", "bob": "5.01"}),
            ((self.bob,), "30.00", {"bob": "30.00"}),
        ]
        for members, amount, expected in cases:
            with self.subTest(members=members, amount=amount):
                shares = variable_share(Decimal(amount), members, household)
                self.assertEqual(
                    {m.user.username: str(v) for m, v in shares.items()}, expected
                )


class HouseholdBreakdownTests(BreakdownAssertions):
    def test_full_period(self) -> None:
        self.record(TransactionType.INCOME, "2000.00", self.alice)
        self.record(TransactionType.INCOME, "1000.00", self.bob)
        rent = make_recurring_expense(self.account, [self.alice, self.bob])
        pay_recurring_expense(rent, period=PERIOD, date=date(2026, 12, 5))
        make_recurring_expense(
            self.account, [self.alice, self.bob], label="Électricité fictive", amount=Decimal("90.00")
        )
        make_recurring_expense(
            self.account, [self.alice], label="Sport fictif", amount=Decimal("50.00")
        )
        self.record(TransactionType.EXPENSE_FIXED, "30.00")  # no linked charge: still spent
        self.record(TransactionType.EXPENSE_VARIABLE, "80.00", self.alice, self.bob)
        self.record(TransactionType.EXPENSE_VARIABLE, "30.00", self.bob)
        self.record(TransactionType.EXPENSE_VARIABLE, "10.01")
        reverse_transaction(self.record(TransactionType.EXPENSE_VARIABLE, "500.00", self.alice))

        breakdown = household_breakdown(PERIOD)

        self.assertEqual(breakdown.period, PERIOD)
        self.assertCents(breakdown.income_total, "3000.00")
        self.assertCents(breakdown.fixed_paid, "630.00")
        self.assertCents(breakdown.fixed_remaining, "140.00")
        self.assertCents(breakdown.fixed_total, "770.00")
        self.assertCents(breakdown.variable_total, "120.01")
        # Fixed: rent 400/200, power 60/30, sport 50/0, unlinked 20/10.
        # Variable: 40/40, 0/30, 5.00/5.01.
        self.assertMember(
            breakdown,
            self.alice,
            income="2000.00",
            prorata="66.67",
            fixed_share="530.00",
            variable_share="45.00",
            remaining_to_live="1425.00",
        )
        self.assertMember(
            breakdown,
            self.bob,
            income="1000.00",
            prorata="33.33",
            fixed_share="240.00",
            variable_share="75.01",
            remaining_to_live="684.99",
        )
        self.assertSharesAddUp(breakdown)

    def test_fallback_prorata_with_incomes_of_the_period(self) -> None:
        self.record(TransactionType.INCOME, "3000.00", self.alice, period="2026-11")
        self.record(TransactionType.INCOME, "1000.00", self.bob, period="2026-11")
        make_recurring_expense(self.account, [self.alice, self.bob])
        breakdown = household_breakdown(PERIOD)
        self.assertEqual(breakdown.prorata.source_period, "2026-11")
        self.assertTrue(breakdown.prorata.is_fallback)
        self.assertMember(
            breakdown, self.alice, income="0.00", prorata="75.00",
            fixed_share="450.00", remaining_to_live="-450.00",
        )
        self.assertMember(
            breakdown, self.bob, income="0.00", prorata="25.00",
            fixed_share="150.00", remaining_to_live="-150.00",
        )
        self.assertSharesAddUp(breakdown)

    def test_no_income_in_the_ledger_splits_fixed_expenses_equally(self) -> None:
        make_recurring_expense(self.account, [self.alice, self.bob])
        breakdown = household_breakdown(PERIOD)
        self.assertTrue(breakdown.prorata.is_equal_split)
        self.assertMember(breakdown, self.alice, prorata="50.00", fixed_share="300.00")
        self.assertMember(breakdown, self.bob, prorata="50.00", fixed_share="300.00")

    def test_inactive_member_has_no_line(self) -> None:
        self.record(TransactionType.INCOME, "1000.00", self.alice)
        self.record(TransactionType.EXPENSE_VARIABLE, "60.00", self.alice, self.bob)
        HouseholdMember.objects.filter(pk=self.bob.pk).update(is_active=False)
        breakdown = household_breakdown(PERIOD)
        self.assertEqual([line.member for line in breakdown.members], [self.alice])
        self.assertMember(breakdown, self.alice, variable_share="60.00")
        self.assertSharesAddUp(breakdown)

    def test_empty_ledger_and_household(self) -> None:
        HouseholdMember.objects.update(is_active=False)
        breakdown = household_breakdown(PERIOD)
        self.assertEqual(breakdown.members, ())
        for name in ("income_total", "fixed_paid", "fixed_remaining", "fixed_total", "variable_total"):
            with self.subTest(figure=name):
                self.assertCents(getattr(breakdown, name), "0.00")

    def test_default_period_is_the_current_month(self) -> None:
        self.assertEqual(household_breakdown().period, current_period())

    def test_malformed_period_is_refused(self) -> None:
        with self.assertRaisesMessage(ValidationError, PERIOD_FORMAT_MESSAGE):
            household_breakdown("2026-13")

