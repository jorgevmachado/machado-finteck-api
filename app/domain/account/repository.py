from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, func, select

from app.domain.account.business import BalanceMovement
from app.domain.account.schema import BalanceFilterSchema
from app.models import (
    Account,
    ScheduledTransaction,
    Transaction,
    TransactionDirectionEnum,
    TransactionStatusEnum,
)
from app.core.repository import BaseRepository

# Só o que já aconteceu entra no saldo: previsto ainda não é dinheiro e
# cancelado nunca foi. A data de competência é a efetivação, não a previsão.
_SETTLED = TransactionStatusEnum.SETTLED

_SOURCE = type[Transaction] | type[ScheduledTransaction]


def _settled_sums(source: _SOURCE, *, filters: BalanceFilterSchema) -> Select[tuple]:
    """Abertura, entradas e saídas de uma fonte, numa passagem só.

    O `LEFT JOIN` parte da conta para que uma conta sem nenhuma linha na fonte
    ainda apareça (com zero). Tudo antes do período vira abertura, tudo dentro
    vira movimento — assim o histórico não é varrido duas vezes.
    """
    before = source.settled_on < filters.start_date
    within = source.settled_on.between(filters.start_date, filters.end_date)
    inflow = source.direction == TransactionDirectionEnum.IN
    outflow = source.direction == TransactionDirectionEnum.OUT

    return (
        select(
            Account.id.label("account_id"),
            func.coalesce(
                func.sum(
                    case(
                        (before & inflow, source.value),
                        (before & outflow, -source.value),
                        else_=0,
                    )
                ),
                0,
            ).label("prior"),
            func.coalesce(
                func.sum(case((within & inflow, source.value), else_=0)), 0
            ).label("inflow"),
            func.coalesce(
                func.sum(case((within & outflow, source.value), else_=0)), 0
            ).label("outflow"),
        )
        .select_from(Account)
        .outerjoin(
            source,
            (source.account_id == Account.id)
            & (source.user_id == Account.user_id)
            & (source.deleted_at.is_(None))
            & (source.status == _SETTLED)
            & (source.settled_on.is_not(None))
            & (source.settled_on <= filters.end_date),
        )
        .group_by(Account.id)
    )


def _decimal(value: object) -> Decimal:
    """Normaliza o retorno do agregado.

    O SQLite devolve `float` para `SUM` sobre `Numeric`; converter pelo `str`
    evita o ruído binário (0.1 + 0.2) e mantém duas casas.
    """
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _starts_before(day: date) -> ColumnElement[bool]:
    """A conta já existia no período.

    Âncora nula (conta sem saldo inicial informado) conta como sempre
    existente. Uma conta ancorada depois do período consultado não existia nele:
    mostrá-la com saldo zero afirmaria algo falso, e com saldo negativo, pior.
    """
    return Account.initial_balance_on.is_(None) | (Account.initial_balance_on <= day)


class AccountRepository(BaseRepository[Account]):
    model = Account
    filter_fields = (
        "id",
        "name",
        "type",
        "is_active",
        "agency",
        "account_number",
        "financial_institution",
    )
    order_fields = ("id", "name", "created_at")
    default_order_by = "name"

    async def find_by_name(self, *, user_id: UUID, name: str) -> Account | None:
        # `name` não é único no banco; LIMIT 1 evita MultipleResultsFound
        # quando há duplicados por corrida — qualquer ocorrência já é duplicata.
        return await self.session.scalar(
            select(Account)
            .where(Account.user_id == user_id, Account.name == name)
            .limit(1)
        )

    async def balance_movements(
        self, *, user_id: UUID, filters: BalanceFilterSchema
    ) -> Sequence[BalanceMovement]:
        """Saldo por conta, somando as duas fontes que o extrato também soma.

        `transactions` guarda o lançamento avulso; `scheduled_transactions`
        guarda a ocorrência de série efetivada, que **não** gera linha em
        `transactions` (`ReceiptService._write_entry` grava só uma das duas,
        conforme o tipo de recibo). Somar apenas a primeira faria o saldo não
        fechar com o extrato.
        """
        self.require_owner(user_id)
        transactions = await self._balance_rows(
            _settled_sums(Transaction, filters=filters),
            user_id=user_id,
            filters=filters,
        )
        scheduled = await self._balance_rows(
            _settled_sums(ScheduledTransaction, filters=filters),
            user_id=user_id,
            filters=filters,
        )
        accounts = await self._balance_accounts(user_id=user_id, filters=filters)

        return [
            BalanceMovement(
                account_id=account.id,
                account_name=account.name,
                initial_balance=Decimal(account.initial_balance or 0),
                initial_balance_on=account.initial_balance_on,
                prior=transactions.get(account.id, {}).get("prior", Decimal("0.00"))
                + scheduled.get(account.id, {}).get("prior", Decimal("0.00")),
                inflow=transactions.get(account.id, {}).get("inflow", Decimal("0.00"))
                + scheduled.get(account.id, {}).get("inflow", Decimal("0.00")),
                outflow=transactions.get(account.id, {}).get("outflow", Decimal("0.00"))
                + scheduled.get(account.id, {}).get("outflow", Decimal("0.00")),
            )
            for account in accounts
        ]

    async def _balance_rows(
        self, query: Select[tuple], *, user_id: UUID, filters: BalanceFilterSchema
    ) -> dict[UUID, dict[str, Decimal]]:
        query = query.where(Account.user_id == user_id, Account.deleted_at.is_(None))
        if filters.account_id is not None:
            query = query.where(Account.id == filters.account_id)
        return {
            row.account_id: {
                "prior": _decimal(row.prior),
                "inflow": _decimal(row.inflow),
                "outflow": _decimal(row.outflow),
            }
            for row in (await self.session.execute(query)).all()
        }

    async def _balance_accounts(
        self, *, user_id: UUID, filters: BalanceFilterSchema
    ) -> Sequence[Account]:
        query = select(Account).where(
            Account.user_id == user_id,
            Account.deleted_at.is_(None),
            _starts_before(filters.end_date),
        )
        if filters.account_id is not None:
            query = query.where(Account.id == filters.account_id)
        return (await self.session.scalars(query.order_by(Account.name))).all()
