"""Axis 4 of docs/SPEC.md section 6, second half: provisioning alerts (section 4.5).

For an account and a period, the alert compares the current balance with the
fixed charges left to pay: ``shortfall`` is what must be transferred to the
account, ``has_warning`` is raised only when the balance is strictly lower
than the remaining charges. Figures are compared as text too (``assertCents``):
on SQLite a sum not rounded to the cent is equal in value but wrong on screen,
and ``-0.00`` is equal to ``0.00`` but wrong on screen as well.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from budget.models import BankAccount, HouseholdMember, TransactionType
from budget.services.balances import (
    AccountProvisioning,
    account_provisioning,
    provisioning_by_account,
)
from budget.services.recurring import current_period, pay_recurring_expense
from budget.services.transactions import (
    create_opening_balance,
    create_transaction,
    reverse_transaction,
)
from budget.tests.factories import make_account, make_member, make_recurring_expense
from budget.tests.test_balances import BalanceAssertions
from common.validators import PERIOD_FORMAT_MESSAGE

PERIOD = "2026-12"


class ProvisioningAssertions(BalanceAssertions):
    def assertFigures(self, status: AccountProvisioning, **expected: str) -> None:
        """Each named figure of the status is a Decimal equal to the expected text."""
        for name, value in expected.items():
            with self.subTest(figure=name):
                self.assertCents(getattr(status, name), value)

    def assertMemberShares(self, status: AccountProvisioning, **expected: str) -> None:
        """Each member (by username) has the expected fixed share, and they add up to the total."""
        shares = status.member_fixed_share
        self.assertEqual(
            {member.user.username: str(value) for member, value in shares.items()},
            expected,
        )
        self.assertEqual(sum(shares.values()), status.fixed_total)


class AccountProvisioningTests(ProvisioningAssertions):
    def setUp(self) -> None:
        self.account = make_account()
        create_opening_balance(
            account=self.account, amount=Decimal("1000.00"), date=date(2026, 12, 1)
        )
        self.rent = make_recurring_expense(self.account)
        self.power = make_recurring_expense(
            self.account, label="Électricité fictive", amount=Decimal("80.00")
        )

    def spend(self, amount: str, transaction_type: str = TransactionType.EXPENSE_VARIABLE) -> None:
        """Record a fictitious expense on the account (amount entered positive)."""
        create_transaction(
            account=self.account,
            transaction_type=transaction_type,
            amount=Decimal(amount),
            date=date(2026, 12, 3),
            label="Dépense fictive",
        )

    def test_account_without_charge_or_transaction(self) -> None:
        status = account_provisioning(make_account(name="Compte vide"), PERIOD)
        self.assertFigures(
            status,
            current_balance="0.00",
            fixed_total="0.00",
            fixed_paid="0.00",
            fixed_remaining="0.00",
            projected_balance="0.00",
            shortfall="0.00",
        )
        self.assertFalse(status.has_warning)

    def test_unpaid_charges_are_all_remaining(self) -> None:
        status = account_provisioning(self.account, PERIOD)
        self.assertEqual(status.period, PERIOD)
        self.assertFigures(
            status,
            current_balance="1000.00",
            fixed_total="680.00",
            fixed_paid="0.00",
            fixed_remaining="680.00",
            projected_balance="320.00",
            shortfall="0.00",
        )
        self.assertFalse(status.has_warning)

    def test_payment_moves_its_actual_amount_to_paid(self) -> None:
        pay_recurring_expense(self.rent, amount=Decimal("610.00"), date=date(2026, 12, 5))
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(
            status,
            current_balance="390.00",
            fixed_total="690.00",
            fixed_paid="610.00",
            fixed_remaining="80.00",
            projected_balance="310.00",
            shortfall="0.00",
        )

    def test_shortfall_exact_when_balance_is_insufficient(self) -> None:
        self.spend("950.00")
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(
            status,
            current_balance="50.00",
            fixed_remaining="680.00",
            projected_balance="-630.00",
            shortfall="630.00",
        )
        self.assertTrue(status.has_warning)

    def test_no_warning_at_equality_then_warning_one_cent_below(self) -> None:
        self.spend("320.00")
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(status, current_balance="680.00", shortfall="0.00")
        self.assertFalse(status.has_warning)
        self.spend("0.01")
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(status, current_balance="679.99", shortfall="0.01")
        self.assertTrue(status.has_warning)

    def test_negative_balance_without_remaining_charge(self) -> None:
        pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        pay_recurring_expense(self.power, date=date(2026, 12, 6))
        self.spend("400.00")
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(
            status,
            current_balance="-80.00",
            fixed_remaining="0.00",
            projected_balance="-80.00",
            shortfall="80.00",
        )
        self.assertTrue(status.has_warning)

    def test_reversed_payment_is_remaining_again(self) -> None:
        payment = pay_recurring_expense(self.rent, date=date(2026, 12, 5))
        reverse_transaction(payment, date=date(2026, 12, 6))
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(
            status,
            current_balance="1000.00",
            fixed_paid="0.00",
            fixed_remaining="680.00",
            fixed_total="680.00",
        )

    def test_payment_counts_on_its_period_only(self) -> None:
        pay_recurring_expense(self.rent, period="2026-11", date=date(2026, 12, 2))
        december = account_provisioning(self.account, PERIOD)
        november = account_provisioning(self.account, "2026-11")
        self.assertFigures(december, fixed_paid="0.00", fixed_remaining="680.00")
        self.assertFigures(november, fixed_paid="600.00", fixed_remaining="80.00")

    def test_charges_not_due_are_ignored(self) -> None:
        make_recurring_expense(self.account, label="Inactive fictive", is_active=False)
        make_recurring_expense(
            self.account, label="Future fictive", start_date=date(2027, 1, 1)
        )
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(status, fixed_remaining="680.00")

    def test_fixed_expense_without_charge_lowers_balance_only(self) -> None:
        self.spend("50.00", TransactionType.EXPENSE_FIXED)
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(
            status, current_balance="950.00", fixed_paid="0.00", fixed_remaining="680.00"
        )

    def test_other_account_is_ignored(self) -> None:
        other = make_account(name="Autre compte")
        other_rent = make_recurring_expense(other, label="Loyer autre compte")
        pay_recurring_expense(other_rent, date=date(2026, 12, 5))
        make_recurring_expense(other, label="Assurance fictive", amount=Decimal("30.00"))
        status = account_provisioning(self.account, PERIOD)
        self.assertFigures(
            status, current_balance="1000.00", fixed_paid="0.00", fixed_remaining="680.00"
        )

    def test_default_period_is_current_month(self) -> None:
        self.assertEqual(account_provisioning(self.account).period, current_period())

    def test_malformed_period_rejected(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            account_provisioning(self.account, "2026-13")
        self.assertIn(PERIOD_FORMAT_MESSAGE, ctx.exception.messages)


class ProvisioningByAccountTests(ProvisioningAssertions):
    def test_active_accounts_only_in_account_order(self) -> None:
        joint = make_account(bank_name="Banque B", name="Joint fictif")
        checking = make_account(bank_name="Banque A", name="Courant fictif")
        make_account(bank_name="Banque A", name="Ancien compte", is_active=False)
        make_recurring_expense(joint)
        statuses = provisioning_by_account(PERIOD)
        self.assertEqual([s.account for s in statuses], [checking, joint])
        self.assertEqual({s.period for s in statuses}, {PERIOD})
        self.assertFigures(statuses[1], fixed_remaining="600.00", shortfall="600.00")
        self.assertTrue(statuses[1].has_warning)
        self.assertFalse(statuses[0].has_warning)

    def test_malformed_period_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            provisioning_by_account("décembre")


class MemberFixedShareTests(ProvisioningAssertions):
    """``member_fixed_share``: the account's fixed charges split as in section 4.4."""

    def setUp(self) -> None:
        self.alice = make_member("alice", "Alice")
        self.bob = make_member("bob", "Bob")
        self.joint = make_account(name="Joint fictif", account_type=BankAccount.AccountType.JOINT)
        self.rent = make_recurring_expense(self.joint, [self.alice, self.bob])
        self.salaries = make_account(name="Courant fictif")

    def earn(self, amount: str, member: HouseholdMember, period: str = PERIOD) -> None:
        """Record a fictitious income of one member, on another account."""
        create_transaction(
            account=self.salaries,
            transaction_type=TransactionType.INCOME,
            amount=Decimal(amount),
            date=date(2026, 12, 1),
            period=period,
            label="Salaire fictif",
            members=[member],
        )

    def test_paid_and_remaining_charges_split_by_prorata(self) -> None:
        self.earn("2000.00", self.alice)
        self.earn("1000.00", self.bob)
        make_recurring_expense(
            self.joint, [self.alice], label="Sport fictif", amount=Decimal("90.00")
        )
        make_recurring_expense(self.joint, label="Box fictive", amount=Decimal("30.00"))
        pay_recurring_expense(self.rent, amount=Decimal("610.00"), date=date(2026, 12, 5))
        status = account_provisioning(self.joint, PERIOD)
        # Rent paid 610.00 split 2:1 = 406.67 / 203.33; sport 90.00 to Alice;
        # box without member: the whole household by prorata, 20.00 / 10.00.
        self.assertFigures(status, fixed_paid="610.00", fixed_remaining="120.00")
        self.assertMemberShares(status, alice="516.67", bob="213.33")

    def test_reversed_payment_is_split_at_its_usual_amount(self) -> None:
        self.earn("2000.00", self.alice)
        self.earn("1000.00", self.bob)
        payment = pay_recurring_expense(self.rent, amount=Decimal("610.00"), date=date(2026, 12, 5))
        reverse_transaction(payment, date=date(2026, 12, 6))
        status = account_provisioning(self.joint, PERIOD)
        self.assertMemberShares(status, alice="400.00", bob="200.00")

    def test_fallback_prorata_then_equal_split(self) -> None:
        status = account_provisioning(self.joint, PERIOD)
        self.assertMemberShares(status, alice="300.00", bob="300.00")
        self.earn("3000.00", self.alice, period="2026-11")
        self.earn("1000.00", self.bob, period="2026-11")
        status = account_provisioning(self.joint, PERIOD)
        self.assertMemberShares(status, alice="450.00", bob="150.00")

    def test_account_without_charge_has_zero_shares(self) -> None:
        status = account_provisioning(make_account(name="Épargne fictive"), PERIOD)
        self.assertMemberShares(status, alice="0.00", bob="0.00")

    def test_by_account_uses_one_prorata_for_all_accounts(self) -> None:
        self.earn("1500.00", self.alice)
        statuses = {s.account: s for s in provisioning_by_account(PERIOD)}
        self.assertMemberShares(statuses[self.joint], alice="600.00", bob="0.00")
        for status in statuses.values():
            with self.subTest(account=str(status.account)):
                self.assertEqual(sum(status.member_fixed_share.values()), status.fixed_total)
