"""Axis 5 of docs/SPEC.md section 6: household prorata (section 4.3).

Each member's weight is their income on the period (a shared income split
between its members); a period without income falls back on the latest earlier
one, then on equal shares. Amounts are split by ``allocate``: each share rounded
half-up to the cent, the shares adding up to the total. Figures are compared as
text too (``assertCents``), so ``50.0`` or ``-0.00`` would fail.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from budget.models import HouseholdMember, Transaction, TransactionType
from budget.services.prorata import allocate, household_prorata, member_incomes
from budget.services.recurring import current_period
from budget.services.transactions import (
    create_internal_transfer,
    create_opening_balance,
    create_transaction,
    reverse_transaction,
)
from budget.tests.factories import make_account, make_member
from budget.tests.test_balances import BalanceAssertions
from common.validators import PERIOD_FORMAT_MESSAGE

PERIOD = "2026-12"


class ProrataAssertions(BalanceAssertions):
    def setUp(self) -> None:
        self.alice = make_member("alice", "Alice")
        self.bob = make_member("bob", "Bob")
        self.account = make_account()

    def earn(self, amount: str, *members: HouseholdMember, period: str = PERIOD) -> Transaction:
        """Record a fictitious income on the period (members optional)."""
        return create_transaction(
            account=self.account,
            transaction_type=TransactionType.INCOME,
            amount=Decimal(amount),
            date=date(2026, 12, 1),
            period=period,
            label="Revenu fictif",
            members=members,
        )

    def assertShares(self, shares: dict[HouseholdMember, Decimal], **expected: str) -> None:
        """Each member (by username) has the expected share, as a Decimal in cents."""
        self.assertEqual(
            {member.user.username: str(value) for member, value in shares.items()},
            expected,
        )
        for value in shares.values():
            self.assertIsInstance(value, Decimal)


class AllocateTests(SimpleTestCase):
    def test_shares_add_up_to_the_amount(self) -> None:
        cases = [
            ("100.00", {"a": 1, "b": 1, "c": 1}, {"a": "33.34", "b": "33.33", "c": "33.33"}),
            ("100.01", {"a": 1, "b": 1}, {"a": "50.00", "b": "50.01"}),
            ("100.00", {"a": 2, "b": 1}, {"a": "66.67", "b": "33.33"}),
            ("850.00", {"a": 1500, "b": 0}, {"a": "850.00", "b": "0.00"}),
            ("-100.01", {"a": 1, "b": 1}, {"a": "-50.00", "b": "-50.01"}),
            ("-10.00", {"a": 1, "b": 0}, {"a": "-10.00", "b": "0.00"}),
        ]
        for amount, weights, expected in cases:
            with self.subTest(amount=amount, weights=weights):
                shares = allocate(
                    Decimal(amount), {k: Decimal(w) for k, w in weights.items()}
                )
                self.assertEqual({k: str(v) for k, v in shares.items()}, expected)
                self.assertEqual(sum(shares.values()), Decimal(amount))

    def test_gap_goes_to_the_largest_weight(self) -> None:
        # 0.10 split 1:2:1 = 0.025 + 0.05 + 0.025, rounded 0.03 + 0.05 + 0.03 = 0.11:
        # the extra cent is taken back from "b", the largest weight, not from "a".
        shares = allocate(
            Decimal("0.10"), {"a": Decimal("1"), "b": Decimal("2"), "c": Decimal("1")}
        )
        self.assertEqual(
            {k: str(v) for k, v in shares.items()}, {"a": "0.03", "b": "0.04", "c": "0.03"}
        )

    def test_empty_weights(self) -> None:
        self.assertEqual(allocate(Decimal("10.00"), {}), {})

    def test_zero_weights_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            allocate(Decimal("10.00"), {"a": Decimal("0"), "b": Decimal("0")})


class MemberIncomesTests(ProrataAssertions):
    def test_two_incomes_and_a_shared_income(self) -> None:
        self.earn("2000.00", self.alice)
        self.earn("1000.00", self.bob)
        self.earn("600.00", self.alice, self.bob)
        self.assertShares(member_incomes(PERIOD), alice="2300.00", bob="1300.00")

    def test_shared_income_with_an_odd_cent(self) -> None:
        self.earn("100.01", self.alice, self.bob)
        self.assertShares(member_incomes(PERIOD), alice="50.00", bob="50.01")

    def test_income_without_member_is_shared_by_the_household(self) -> None:
        self.earn("300.00")
        self.assertShares(member_incomes(PERIOD), alice="150.00", bob="150.00")

    def test_inactive_member_is_left_out(self) -> None:
        carol = make_member("carol", "Carol")
        self.earn("900.00", self.alice, carol)
        HouseholdMember.objects.filter(pk=carol.pk).update(is_active=False)
        self.assertShares(member_incomes(PERIOD), alice="900.00", bob="0.00")

    def test_only_counted_incomes(self) -> None:
        """Reversed incomes, other types and other periods never count."""
        savings = make_account(name="Épargne fictive")
        self.earn("1000.00", self.alice)
        reverse_transaction(self.earn("5000.00", self.bob))
        self.earn("700.00", self.bob, period="2026-11")
        create_opening_balance(
            account=savings, amount=Decimal("3000.00"), date=date(2026, 12, 1)
        )
        create_internal_transfer(
            source_account=self.account,
            destination_account=savings,
            amount=Decimal("400.00"),
            date=date(2026, 12, 2),
            label="Virement fictif",
        )
        create_transaction(
            account=self.account,
            transaction_type=TransactionType.EXPENSE_VARIABLE,
            amount=Decimal("50.00"),
            date=date(2026, 12, 3),
            label="Courses fictives",
            members=[self.bob],
        )
        self.assertShares(member_incomes(PERIOD), alice="1000.00", bob="0.00")

    def test_no_active_member(self) -> None:
        HouseholdMember.objects.update(is_active=False)
        self.earn("100.00")
        self.assertEqual(member_incomes(PERIOD), {})


class HouseholdProrataTests(ProrataAssertions):
    def test_prorata_of_the_period(self) -> None:
        self.earn("2000.00", self.alice)
        self.earn("1000.00", self.bob)
        self.earn("600.00", self.alice, self.bob)
        prorata = household_prorata(PERIOD)
        self.assertEqual(prorata.source_period, PERIOD)
        self.assertFalse(prorata.is_fallback)
        self.assertFalse(prorata.is_equal_split)
        # 2300 / 3600 = 63.888...% ; 1300 / 3600 = 36.111...%
        self.assertShares(prorata.percentages, alice="63.89", bob="36.11")
        self.assertShares(prorata.split(Decimal("1000.00")), alice="638.89", bob="361.11")

    def test_single_member_with_income(self) -> None:
        self.earn("1500.00", self.alice)
        prorata = household_prorata(PERIOD)
        self.assertShares(prorata.percentages, alice="100.00", bob="0.00")
        self.assertShares(prorata.split(Decimal("850.00")), alice="850.00", bob="0.00")

    def test_fallback_on_the_latest_earlier_period(self) -> None:
        self.earn("1000.00", self.alice, period="2026-10")
        self.earn("3000.00", self.alice, period="2026-11")
        self.earn("1000.00", self.bob, period="2026-11")
        self.earn("9000.00", self.bob, period="2027-01")  # later: never used
        prorata = household_prorata(PERIOD)
        self.assertEqual(prorata.period, PERIOD)
        self.assertEqual(prorata.source_period, "2026-11")
        self.assertTrue(prorata.is_fallback)
        self.assertShares(prorata.percentages, alice="75.00", bob="25.00")
        self.assertShares(member_incomes(PERIOD), alice="0.00", bob="0.00")

    def test_fallback_skips_a_period_with_only_reversed_incomes(self) -> None:
        self.earn("1000.00", self.bob, period="2026-10")
        reverse_transaction(self.earn("3000.00", self.alice, period="2026-11"))
        prorata = household_prorata(PERIOD)
        self.assertEqual(prorata.source_period, "2026-10")
        self.assertShares(prorata.percentages, alice="0.00", bob="100.00")

    def test_no_income_in_the_whole_ledger(self) -> None:
        prorata = household_prorata(PERIOD)
        self.assertIsNone(prorata.source_period)
        self.assertTrue(prorata.is_equal_split)
        self.assertFalse(prorata.is_fallback)
        self.assertShares(prorata.percentages, alice="50.00", bob="50.00")
        self.assertShares(prorata.split(Decimal("100.01")), alice="50.00", bob="50.01")

    def test_no_active_member(self) -> None:
        HouseholdMember.objects.update(is_active=False)
        prorata = household_prorata(PERIOD)
        self.assertEqual(prorata.split(Decimal("100.00")), {})

    def test_default_period_is_the_current_month(self) -> None:
        self.assertEqual(household_prorata().period, current_period())

    def test_malformed_period_is_refused(self) -> None:
        for function in (household_prorata, member_incomes):
            with self.subTest(function=function.__name__):
                with self.assertRaisesMessage(ValidationError, PERIOD_FORMAT_MESSAGE):
                    function("2026-13")
