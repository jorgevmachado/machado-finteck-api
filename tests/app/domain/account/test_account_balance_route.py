from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.domain.account.route import account_service, router
from app.domain.account.schema import (
    AccountBalanceSchema,
    BalanceSummarySchema,
)
from app.domain.account.service import AccountService


def _summary() -> BalanceSummarySchema:
    return BalanceSummarySchema(
        start_date=date(2026, 2, 1),
        end_date=date(2026, 2, 28),
        accounts=[
            AccountBalanceSchema(
                account_id=uuid4(),
                account_name="Conta corrente",
                opening_balance=Decimal("500.00"),
                inflow=Decimal("5000.00"),
                outflow=Decimal("5500.00"),
                closing_balance=Decimal("0.00"),
            )
        ],
        opening_balance=Decimal("500.00"),
        inflow=Decimal("5000.00"),
        outflow=Decimal("5500.00"),
        closing_balance=Decimal("0.00"),
    )


def _client(user, *, authenticated: bool = True) -> tuple[TestClient, AsyncMock]:
    app = FastAPI()
    app.include_router(router, prefix="/accounts")
    service = AsyncMock(spec=AccountService)
    service.balance.return_value = _summary()
    app.dependency_overrides[account_service] = lambda: service
    if authenticated:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), service


@pytest.mark.parametrize("authenticated", [False, True])
def test_balance_route_authenticates_and_delegates(user, authenticated):
    client, service = _client(user, authenticated=authenticated)

    with client:
        response = client.get(
            "/accounts/balance",
            params={"start_date": "2026-02-01", "end_date": "2026-02-28"},
        )

    if not authenticated:
        assert response.status_code == 401
        service.balance.assert_not_awaited()
        return
    assert response.status_code == 200
    assert response.json()["closing_balance"] == "0.00"
    service.balance.assert_awaited_once()


def test_balance_route_is_not_parsed_as_an_account_identifier(user):
    """`/accounts/balance` tem de resolver antes de `/accounts/{account_id}`.

    Sem essa ordem, `balance` seria lido como UUID e a rota devolveria 422.
    """
    client, service = _client(user)

    with client:
        response = client.get(
            "/accounts/balance",
            params={"start_date": "2026-02-01", "end_date": "2026-02-28"},
        )

    assert response.status_code == 200
    service.balance.assert_awaited_once()


def test_balance_route_rejects_an_end_date_before_the_start(user):
    client, service = _client(user)

    with client:
        response = client.get(
            "/accounts/balance",
            params={"start_date": "2026-02-28", "end_date": "2026-02-01"},
        )

    assert response.status_code == 422
    service.balance.assert_not_awaited()


def test_balance_route_rejects_an_unknown_filter(user):
    client, service = _client(user)

    with client:
        response = client.get(
            "/accounts/balance",
            params={
                "start_date": "2026-02-01",
                "end_date": "2026-02-28",
                "subcategory_id": str(uuid4()),
            },
        )

    assert response.status_code == 422
    service.balance.assert_not_awaited()


def test_balance_route_forwards_the_account_filter(user):
    account_id = uuid4()
    client, service = _client(user)

    with client:
        client.get(
            "/accounts/balance",
            params={
                "start_date": "2026-02-01",
                "end_date": "2026-02-28",
                "account_id": str(account_id),
            },
        )

    filters = service.balance.await_args.kwargs["page_filter"]
    assert filters.account_id == account_id
