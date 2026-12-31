from __future__ import annotations

from typing import TYPE_CHECKING

from uuid import UUID, uuid4
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import table_registry, default_lazy

from app.models import utcnow
from app.models.account.enums import AccountTypeEnum

if TYPE_CHECKING:
    from app.models import ScheduledTransaction, Transaction, TransactionSeries


@table_registry.mapped_as_dataclass
class Account:
    __tablename__ = "accounts"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)

    name: Mapped[str] = mapped_column(String, nullable=False)

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    type: Mapped[AccountTypeEnum] = mapped_column(
        SAEnum(AccountTypeEnum, name="accounttypeenum"),
        nullable=False,
    )

    account_number: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )

    agency: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )

    financial_institution: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )
    color: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )
    icon: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    # Data a partir da qual `initial_balance` vale. Nula junto com um saldo
    # inicial preenchido é rejeitado no schema: sem data não há como decidir se
    # o valor entra na abertura de um período anterior.
    initial_balance_on: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        default=None,
    )
    # Saldo que a conta já tinha antes da primeira transação registrada. A soma
    # de tudo antes de um período é a abertura daquele período; zero é o padrão
    # para quem nunca informou nada.
    initial_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0",
    )

    # Auto-generated / server-managed — excluded from __init__
    id: Mapped[UUID] = mapped_column(
        primary_key=True, default_factory=uuid4, init=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default_factory=utcnow, init=False
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None, init=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None, init=False
    )

    transactions: Mapped[list["Transaction"]] = relationship(
        lazy=default_lazy,
        default_factory=list,
        init=False,
        repr=False,
        back_populates="account",
    )

    transaction_series: Mapped[list["TransactionSeries"]] = relationship(
        lazy=default_lazy,
        default_factory=list,
        init=False,
        repr=False,
        back_populates="account",
    )

    scheduled_transactions: Mapped[list["ScheduledTransaction"]] = relationship(
        lazy=default_lazy,
        default_factory=list,
        init=False,
        repr=False,
        back_populates="account",
    )
