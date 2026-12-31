from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.domain.account.business import (
    BalanceMovement,
    account_balance,
    opening_balance,
    summarize,
)
from app.domain.account.schema import BalanceFilterSchema

ACCOUNT_ID = uuid4()
JANUARY = date(2026, 1, 1)
FEBRUARY = date(2026, 2, 1)


def movement(
    *,
    initial_balance: str = "0.00",
    initial_balance_on: date | None = None,
    prior: str = "0.00",
    inflow: str = "0.00",
    outflow: str = "0.00",
) -> BalanceMovement:
    return BalanceMovement(
        account_id=ACCOUNT_ID,
        account_name="Conta corrente",
        initial_balance=Decimal(initial_balance),
        initial_balance_on=initial_balance_on,
        prior=Decimal(prior),
        inflow=Decimal(inflow),
        outflow=Decimal(outflow),
    )


class TestOpeningBalance:
    def test_starts_from_zero_without_history(self):
        assert opening_balance(movement(), FEBRUARY) == Decimal("0.00")

    def test_sums_the_history_before_the_period(self):
        # O 500 de janeiro é a abertura de fevereiro.
        assert opening_balance(movement(prior="500.00"), FEBRUARY) == Decimal("500.00")

    def test_includes_the_initial_balance_when_it_anchors_before_the_period(self):
        result = opening_balance(
            movement(initial_balance="1000.00", initial_balance_on=JANUARY),
            FEBRUARY,
        )

        assert result == Decimal("1000.00")

    def test_ignores_the_initial_balance_when_it_anchors_inside_the_period(self):
        # Saldo informado em 01/02 não pode aparecer na abertura de fevereiro:
        # ele já é o ponto de partida, não um acréscimo.
        result = opening_balance(
            movement(initial_balance="1000.00", initial_balance_on=FEBRUARY),
            FEBRUARY,
        )

        assert result == Decimal("0.00")

    def test_ignores_the_initial_balance_anchored_after_the_period(self):
        result = opening_balance(
            movement(initial_balance="1000.00", initial_balance_on=date(2026, 3, 1)),
            FEBRUARY,
        )

        assert result == Decimal("0.00")


class TestAccountBalance:
    def test_keeps_closing_equal_to_opening_plus_inflow_minus_outflow(self):
        result = account_balance(
            movement(prior="500.00", inflow="5000.00", outflow="5500.00"),
            FEBRUARY,
        )

        assert result.opening_balance == Decimal("500.00")
        assert result.closing_balance == Decimal("0.00")

    def test_carries_the_january_surplus_into_the_february_opening(self):
        """Caso do dev: jan 5000/4500 → 500; fev 5000/5500 → 0."""
        january = account_balance(movement(inflow="5000.00", outflow="4500.00"), JANUARY)
        february = account_balance(
            movement(
                prior=str(january.closing_balance),
                inflow="5000.00",
                outflow="5500.00",
            ),
            FEBRUARY,
        )

        assert january.closing_balance == Decimal("500.00")
        assert february.opening_balance == Decimal("500.00")
        assert february.closing_balance == Decimal("0.00")

    def test_keeps_a_negative_closing_for_an_overdraft(self):
        result = account_balance(movement(outflow="120.00"), JANUARY)

        assert result.closing_balance == Decimal("-120.00")

    def test_exposes_the_account_identity(self):
        result = account_balance(movement(), JANUARY)

        assert result.account_id == ACCOUNT_ID
        assert result.account_name == "Conta corrente"


class TestSummarize:
    def test_consolidates_the_accounts(self):
        balances = [
            account_balance(movement(inflow="100.00"), JANUARY),
            account_balance(
                movement(inflow="50.00", outflow="20.00", prior="10.00"), JANUARY
            ),
        ]

        result = summarize(balances, start_date=JANUARY, end_date=date(2026, 1, 31))

        assert result.inflow == Decimal("150.00")
        assert result.outflow == Decimal("20.00")
        assert result.opening_balance == Decimal("10.00")
        assert result.closing_balance == Decimal("140.00")

    def test_totals_zero_for_no_accounts(self):
        result = summarize([], start_date=JANUARY, end_date=date(2026, 1, 31))

        assert result.accounts == []
        assert result.closing_balance == Decimal("0.00")

    def test_total_closing_equals_the_sum_of_the_lines(self):
        balances = [
            account_balance(movement(prior="30.00", outflow="10.00"), JANUARY),
            account_balance(movement(inflow="7.50"), JANUARY),
        ]

        result = summarize(balances, start_date=JANUARY, end_date=date(2026, 1, 31))

        assert result.closing_balance == sum(
            (balance.closing_balance for balance in balances), Decimal("0.00")
        )


class TestBalanceFilterSchema:
    def test_accepts_a_period_within_a_day(self):
        schema = BalanceFilterSchema(start_date=JANUARY, end_date=JANUARY)

        assert schema.account_id is None

    def test_rejects_an_end_date_before_the_start(self):
        with pytest.raises(ValidationError):
            BalanceFilterSchema(start_date=FEBRUARY, end_date=JANUARY)

    def test_rejects_an_unknown_filter(self):
        with pytest.raises(ValidationError):
            BalanceFilterSchema(
                start_date=JANUARY, end_date=FEBRUARY, subcategory_id=uuid4()
            )
