from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.database.base import table_registry
from app.domain.account.repository import AccountRepository, _decimal
from app.domain.account.schema import BalanceFilterSchema
from app.domain.account.service import AccountService
from app.models import (
    Account,
    AccountTypeEnum,
    Role,
    ScheduledTransaction,
    Transaction,
    TransactionDirectionEnum,
    TransactionSeries,
    TransactionStatusEnum,
    User,
    utcnow,
)

pytestmark = pytest.mark.asyncio

JANUARY_START = date(2026, 1, 1)
JANUARY_END = date(2026, 1, 31)
FEBRUARY_START = date(2026, 2, 1)
FEBRUARY_END = date(2026, 2, 28)


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync: table_registry.metadata.create_all(
                sync,
                tables=[
                    Role.__table__,
                    User.__table__,
                    Account.__table__,
                    TransactionSeries.__table__,
                    Transaction.__table__,
                    ScheduledTransaction.__table__,
                ],
            )
        )
    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened
    await engine.dispose()


@pytest.fixture
def owner(session):
    return SimpleNamespace(id=uuid4(), username="balance-user")


async def _persist_user(session: AsyncSession, owner: SimpleNamespace) -> User:
    suffix = uuid4().hex
    role = Role(name="User", name_code=suffix, description="Balance test")
    session.add(role)
    await session.flush()
    user = User(
        role_id=role.id,
        name="Balance test",
        email=f"{suffix}@balance.test",
        username=owner.username,
        date_of_birth=utcnow().date(),
    )
    session.add(user)
    await session.flush()
    # O `id` é gerado pelo model; o `owner` é só a identidade que o service usa.
    owner.id = user.id
    return user


async def _account(
    session: AsyncSession,
    owner: SimpleNamespace,
    *,
    name: str = "Conta corrente",
    initial_balance: str = "0.00",
    initial_balance_on: date | None = None,
) -> Account:
    account = Account(
        user_id=owner.id,
        name=name,
        type=AccountTypeEnum.CHECKING,
        is_active=True,
        description=None,
        account_number=None,
        agency=None,
        financial_institution=None,
        color=None,
        icon=None,
        initial_balance=Decimal(initial_balance),
        initial_balance_on=initial_balance_on,
    )
    session.add(account)
    await session.flush()
    return account


def _transaction(
    owner: SimpleNamespace,
    account: Account,
    *,
    value: str,
    direction: TransactionDirectionEnum,
    settled_on: date,
    status: TransactionStatusEnum = TransactionStatusEnum.SETTLED,
    deleted: bool = False,
    expected_on: date | None = None,
) -> Transaction:
    entity = Transaction(
        user_id=owner.id,
        account_id=account.id,
        subcategory_id=None,
        credit_card_id=None,
        receipt_payment_id=None,
        name="Movimento",
        value=Decimal(value),
        direction=direction,
        status=status,
        expected_on=expected_on or settled_on,
        settled_on=settled_on,
        note=None,
    )
    # `deleted_at` é server-managed (`init=False`), então só pode ser atribuído.
    if deleted:
        entity.deleted_at = utcnow()
    return entity


def _series(owner: SimpleNamespace, account: Account) -> TransactionSeries:
    return TransactionSeries(
        user_id=owner.id,
        account_id=account.id,
        subcategory_id=None,
        credit_card_id=None,
        name="Parcela",
        value=Decimal("200.00"),
        direction=TransactionDirectionEnum.OUT,
        kind="CLOSED",
        start_date=date(2026, 1, 10),
        end_date=None,
        frequency_unit="MONTH",
        frequency_interval=1,
        week_day=None,
        day_of_month=10,
        month=None,
        installments=12,
        note=None,
    )


def _occurrence(
    owner: SimpleNamespace,
    account: Account,
    series: TransactionSeries,
    *,
    value: str = "200.00",
    settled_on: date = date(2026, 1, 10),
) -> ScheduledTransaction:
    return ScheduledTransaction(
        user_id=owner.id,
        account_id=account.id,
        transaction_series_id=series.id,
        subcategory_id=None,
        credit_card_id=None,
        receipt_payment_id=None,
        name="Parcela 1",
        value=Decimal(value),
        direction=TransactionDirectionEnum.OUT,
        status=TransactionStatusEnum.SETTLED,
        expected_on=settled_on,
        settled_on=settled_on,
        occurrence_on=settled_on,
        occurrence_index=1,
        note=None,
    )


async def _summary(
    session: AsyncSession, owner: SimpleNamespace, start: date, end: date, **kwargs
):
    service = AccountService(AccountRepository(session))
    filters = BalanceFilterSchema(start_date=start, end_date=end, **kwargs)
    return await service.balance(user=owner, page_filter=filters)


class TestCarryOver:
    async def test_carries_the_january_surplus_into_the_february_opening(
        self, session, owner
    ):
        """Caso do dev: jan 5000/4500 → 500; fev 5000/5500 → 0."""
        await _persist_user(session, owner)
        account = await _account(session, owner)
        session.add_all(
            [
                _transaction(
                    owner,
                    account,
                    value="5000.00",
                    direction=TransactionDirectionEnum.IN,
                    settled_on=date(2026, 1, 5),
                ),
                _transaction(
                    owner,
                    account,
                    value="4500.00",
                    direction=TransactionDirectionEnum.OUT,
                    settled_on=date(2026, 1, 20),
                ),
                _transaction(
                    owner,
                    account,
                    value="5000.00",
                    direction=TransactionDirectionEnum.IN,
                    settled_on=date(2026, 2, 5),
                ),
                _transaction(
                    owner,
                    account,
                    value="5500.00",
                    direction=TransactionDirectionEnum.OUT,
                    settled_on=date(2026, 2, 10),
                ),
            ]
        )
        await session.commit()

        january = await _summary(session, owner, JANUARY_START, JANUARY_END)
        february = await _summary(session, owner, FEBRUARY_START, FEBRUARY_END)

        assert january.accounts[0].closing_balance == Decimal("500.00")
        assert february.accounts[0].opening_balance == Decimal("500.00")
        assert february.accounts[0].inflow == Decimal("5000.00")
        assert february.accounts[0].outflow == Decimal("5500.00")
        assert february.accounts[0].closing_balance == Decimal("0.00")

    async def test_keeps_january_unchanged_after_reading_february(self, session, owner):
        await _persist_user(session, owner)
        account = await _account(session, owner)
        session.add(
            _transaction(
                owner,
                account,
                value="500.00",
                direction=TransactionDirectionEnum.IN,
                settled_on=date(2026, 1, 5),
            )
        )
        await session.commit()

        await _summary(session, owner, FEBRUARY_START, FEBRUARY_END)
        january = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert january.accounts[0].closing_balance == Decimal("500.00")


class TestSettledOnly:
    async def test_excludes_pending_entries(self, session, owner):
        await _persist_user(session, owner)
        account = await _account(session, owner)
        session.add(
            _transaction(
                owner,
                account,
                value="100.00",
                direction=TransactionDirectionEnum.IN,
                settled_on=date(2026, 1, 5),
                status=TransactionStatusEnum.PENDING,
            )
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts[0].closing_balance == Decimal("0.00")

    async def test_excludes_canceled_entries(self, session, owner):
        await _persist_user(session, owner)
        account = await _account(session, owner)
        session.add(
            _transaction(
                owner,
                account,
                value="100.00",
                direction=TransactionDirectionEnum.IN,
                settled_on=date(2026, 1, 5),
                status=TransactionStatusEnum.CANCELED,
            )
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts[0].closing_balance == Decimal("0.00")

    async def test_excludes_soft_deleted_entries(self, session, owner):
        await _persist_user(session, owner)
        account = await _account(session, owner)
        session.add(
            _transaction(
                owner,
                account,
                value="100.00",
                direction=TransactionDirectionEnum.IN,
                settled_on=date(2026, 1, 5),
                deleted=True,
            )
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts[0].closing_balance == Decimal("0.00")

    async def test_uses_the_settlement_date_not_the_expected_one(self, session, owner):
        """Pago em 02/02 conta em fevereiro, mesmo previsto para janeiro."""
        await _persist_user(session, owner)
        account = await _account(session, owner)
        session.add(
            _transaction(
                owner,
                account,
                value="300.00",
                direction=TransactionDirectionEnum.OUT,
                settled_on=date(2026, 2, 2),
                expected_on=date(2026, 1, 30),
            )
        )
        await session.commit()

        january = await _summary(session, owner, JANUARY_START, JANUARY_END)
        february = await _summary(session, owner, FEBRUARY_START, FEBRUARY_END)

        assert january.accounts[0].outflow == Decimal("0.00")
        assert february.accounts[0].outflow == Decimal("300.00")


class TestScheduledOccurrences:
    async def test_includes_settled_series_occurrences(self, session, owner):
        """Ocorrência efetivada vive só em `scheduled_transactions`.

        A confirmação de recibo grava uma fonte **ou** a outra, nunca as duas:
        sem somar esta tabela o saldo não fecha com o extrato.
        """
        await _persist_user(session, owner)
        account = await _account(session, owner)
        series = _series(owner, account)
        session.add(series)
        await session.flush()
        session.add(_occurrence(owner, account, series))
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts[0].outflow == Decimal("200.00")
        assert result.accounts[0].closing_balance == Decimal("-200.00")

    async def test_sums_both_sources_without_double_counting(self, session, owner):
        await _persist_user(session, owner)
        account = await _account(session, owner)
        series = _series(owner, account)
        session.add(series)
        await session.flush()
        session.add_all(
            [
                _transaction(
                    owner,
                    account,
                    value="100.00",
                    direction=TransactionDirectionEnum.IN,
                    settled_on=date(2026, 1, 5),
                ),
                _occurrence(owner, account, series),
            ]
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts[0].inflow == Decimal("100.00")
        assert result.accounts[0].outflow == Decimal("200.00")
        assert result.accounts[0].closing_balance == Decimal("-100.00")


class TestAccountLifecycle:
    async def test_lists_an_account_without_movements_at_zero(self, session, owner):
        await _persist_user(session, owner)
        await _account(session, owner)
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert len(result.accounts) == 1
        assert result.accounts[0].closing_balance == Decimal("0.00")

    async def test_lists_an_account_without_movements_at_its_initial_balance(
        self, session, owner
    ):
        await _persist_user(session, owner)
        await _account(
            session,
            owner,
            initial_balance="1000.00",
            initial_balance_on=date(2025, 12, 1),
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts[0].opening_balance == Decimal("1000.00")
        assert result.accounts[0].closing_balance == Decimal("1000.00")

    async def test_hides_an_account_anchored_after_the_period(self, session, owner):
        await _persist_user(session, owner)
        await _account(
            session,
            owner,
            initial_balance="1000.00",
            initial_balance_on=date(2026, 6, 1),
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts == []

    async def test_hides_a_deleted_account(self, session, owner):
        await _persist_user(session, owner)
        account = await _account(session, owner)
        account.deleted_at = utcnow()
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts == []

    async def test_does_not_leak_another_users_account(self, session, owner):
        await _persist_user(session, owner)
        stranger = SimpleNamespace(id=uuid4(), username="stranger")
        await _persist_user(session, stranger)
        await _account(session, stranger, name="Conta alheia")
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.accounts == []


class TestFilter:
    async def test_returns_only_the_requested_account(self, session, owner):
        await _persist_user(session, owner)
        first = await _account(session, owner, name="Primeira")
        await _account(session, owner, name="Segunda")
        await session.commit()

        result = await _summary(
            session, owner, JANUARY_START, JANUARY_END, account_id=first.id
        )

        assert [account.account_name for account in result.accounts] == ["Primeira"]

    async def test_consolidates_the_total_across_accounts(self, session, owner):
        await _persist_user(session, owner)
        first = await _account(session, owner, name="Primeira")
        second = await _account(session, owner, name="Segunda")
        session.add_all(
            [
                _transaction(
                    owner,
                    first,
                    value="100.00",
                    direction=TransactionDirectionEnum.IN,
                    settled_on=date(2026, 1, 5),
                ),
                _transaction(
                    owner,
                    second,
                    value="40.00",
                    direction=TransactionDirectionEnum.OUT,
                    settled_on=date(2026, 1, 6),
                ),
            ]
        )
        await session.commit()

        result = await _summary(session, owner, JANUARY_START, JANUARY_END)

        assert result.inflow == Decimal("100.00")
        assert result.outflow == Decimal("40.00")
        assert result.closing_balance == Decimal("60.00")


class TestDecimalNormalization:
    def test_maps_a_null_sum_to_zero(self):
        # `SUM` sem linha nenhuma devolve NULL; sem isso o saldo viraria `None`.
        assert _decimal(None) == Decimal("0.00")

    def test_quantizes_a_float_sum_to_cents(self):
        # O SQLite devolve float para `SUM` sobre `Numeric`.
        assert _decimal(0.1 + 0.2) == Decimal("0.30")

    def test_keeps_the_decimal_precision_of_a_numeric_sum(self):
        assert _decimal(Decimal("1234.567")) == Decimal("1234.57")
