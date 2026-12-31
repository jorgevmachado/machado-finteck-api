from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID

from fastapi import HTTPException

from app.core.logging import LoggingParams
from app.domain.account.business import account_balance, summarize
from app.domain.account.repository import AccountRepository
from app.domain.account.schema import (
    AccountSchema,
    AccountCreateSchema,
    AccountUpdateSchema,
    AccountSeedSchema,
    BalanceFilterSchema,
    BalanceSummarySchema,
)
from app.domain.account.seeds import load_seeds_accounts
from app.models import Account, AccountTypeEnum, User
from app.core.service import BaseService

logger = logging.getLogger(__name__)


class AccountService(
    BaseService[Account, AccountCreateSchema, AccountUpdateSchema, AccountSchema]
):
    repository_class = AccountRepository
    repository: AccountRepository

    def __init__(self, repository: AccountRepository) -> None:
        super().__init__(
            repository,
            alias="Account",
            logger_params=LoggingParams(
                logger=logger, service="AccountService", operation="account"
            ),
            schema_class=AccountSchema,
            cache_prefix="account",
        )

    def _build_entity(self, user_id: UUID, data: dict[str, object]) -> Account:
        name = data.get("name")
        account_type = data.get("type")
        if not isinstance(name, str) or not isinstance(account_type, AccountTypeEnum):
            raise ValueError("Account requires a name and type")
        is_active = data.get("is_active")
        if not isinstance(is_active, bool):
            raise ValueError("Account requires is_active")
        icon = data.get("icon")
        color = data.get("color")
        agency = data.get("agency")
        description = data.get("description")
        account_number = data.get("account_number")
        financial_institution = data.get("financial_institution")
        initial_balance = data.get("initial_balance")
        initial_balance_on = data.get("initial_balance_on")
        return Account(
            user_id=user_id,
            name=name,
            type=account_type,
            icon=icon if isinstance(icon, str) else None,
            color=color if isinstance(color, str) else None,
            agency=agency if isinstance(agency, str) else None,
            description=description if isinstance(description, str) else None,
            account_number=account_number if isinstance(account_number, str) else None,
            financial_institution=(
                financial_institution
                if isinstance(financial_institution, str)
                else None
            ),
            is_active=is_active,
            initial_balance=(
                initial_balance
                if isinstance(initial_balance, Decimal)
                else Decimal("0.00")
            ),
            initial_balance_on=(
                initial_balance_on if isinstance(initial_balance_on, date) else None
            ),
        )

    async def _normalize(
        self, data: dict[str, object], user: User, entity_id: UUID | None = None
    ) -> dict[str, object]:
        if "name" in data:
            name = data["name"]
            if not isinstance(name, str):
                raise ValueError("Account name must be a string")
            duplicate = await self.repository.find_by_name(user_id=user.id, name=name)
            if duplicate is not None and (
                entity_id is None or duplicate.id != entity_id
            ):
                raise HTTPException(
                    status_code=HTTPStatus.CONFLICT,
                    detail="Account already exists",
                )
        if entity_id is not None:
            await self._check_initial_balance_pair(data, user, entity_id)
        return data

    async def _check_initial_balance_pair(
        self, data: dict[str, object], user: User, entity_id: UUID
    ) -> None:
        """Valida o par saldo/data contra o que já está gravado.

        Um update parcial pode trazer só um dos dois campos; nesse caso o outro
        vem da entidade. Sem essa checagem o usuário conseguiria zerar o saldo
        mantendo a data, ou trocar a data de um saldo inexistente.
        """
        if "initial_balance" not in data and "initial_balance_on" not in data:
            return
        stored = await self._get(entity_id, user)
        balance = data.get("initial_balance", stored.initial_balance)
        balance_on = data.get("initial_balance_on", stored.initial_balance_on)
        if balance != 0 and balance_on is None:
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_CONTENT,
                detail="initial_balance_on is required when initial_balance is not zero",
            )
        if balance == 0 and balance_on is not None:
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_CONTENT,
                detail="initial_balance_on requires a non-zero initial_balance",
            )

    async def balance(
        self, *, user: User, page_filter: BalanceFilterSchema
    ) -> BalanceSummarySchema:
        """Saldo por conta do período, calculado na leitura.

        Nada é gravado: a abertura de um período é a soma do histórico
        anterior, então corrigir uma transação antiga corrige todos os meses
        seguintes sem recálculo.
        """
        async with self._operation("balance", user.username):
            movements = await self.repository.balance_movements(
                user_id=user.id, filters=page_filter
            )
            balances = [
                account_balance(movement, page_filter.start_date)
                for movement in movements
            ]
            return summarize(
                balances,
                start_date=page_filter.start_date,
                end_date=page_filter.end_date,
            )

    async def seed_defaults(self, user: User) -> AccountSeedSchema:
        async with self._operation("seed_defaults", user.username):
            payloads = load_seeds_accounts()
            created: list[Account] = []
            skipped = 0
            async with self.repository.transaction():
                for payload in payloads:
                    existing = await self.repository.find_by_name(
                        name=payload.name, user_id=user.id
                    )
                    if existing is not None:
                        skipped += 1
                        continue
                    entity = self._build_entity(user.id, payload.model_dump())
                    await self.repository.save(entity, user_id=user.id)
                    created.append(entity)
            if created:
                await self._invalidate_cache(user, created[0], "seed_defaults")
            return AccountSeedSchema(created=len(created), skipped=skipped)
