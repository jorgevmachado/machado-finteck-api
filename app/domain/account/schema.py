from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import AccountTypeEnum


class AccountSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    icon: str | None = None
    type: AccountTypeEnum
    name: str
    color: str | None = None
    agency: str | None = None
    is_active: bool
    description: str | None = None
    account_number: str | None = None
    financial_institution: str | None = None
    initial_balance: Decimal = Decimal("0.00")
    initial_balance_on: date | None = None
    created_at: datetime
    updated_at: datetime | None = None
    deleted_at: datetime | None = None


class AccountCreateSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    icon: str | None = None
    type: AccountTypeEnum
    name: str
    color: str | None = None
    agency: str | None = None
    is_active: bool = True
    description: str | None = None
    account_number: str | None = None
    financial_institution: str | None = None
    initial_balance: Decimal = Decimal("0.00")
    initial_balance_on: date | None = None

    @model_validator(mode="after")
    def validate_initial_balance_pair(self) -> "AccountCreateSchema":
        """Um saldo inicial sem data é ambíguo: não há como saber se ele vale
        antes do período consultado. Por isso os dois andam juntos.
        """
        if self.initial_balance != 0 and self.initial_balance_on is None:
            raise ValueError(
                "initial_balance_on is required when initial_balance is not zero"
            )
        if self.initial_balance == 0 and self.initial_balance_on is not None:
            raise ValueError("initial_balance_on requires a non-zero initial_balance")
        return self


class AccountUpdateSchema(BaseModel):
    """Update parcial: só os campos enviados são aplicados.

    O par saldo/data é validado no service, contra o que já está gravado — aqui
    um campo ausente pode significar "manter o atual".
    """

    model_config = ConfigDict(from_attributes=True)

    icon: str | None = None
    type: AccountTypeEnum | None = None
    name: str | None = None
    color: str | None = None
    agency: str | None = None
    is_active: bool | None = None
    description: str | None = None
    account_number: str | None = None
    financial_institution: str | None = None
    initial_balance: Decimal | None = None
    initial_balance_on: date | None = None

    @field_validator("type", "name", "is_active")
    @classmethod
    def reject_explicit_null(
        cls, value: AccountTypeEnum | str | bool | None
    ) -> AccountTypeEnum | str | bool:
        if value is None:
            raise ValueError("Field cannot be null")
        return value


class AccountSeedSchema(BaseModel):
    created: int
    skipped: int


class BalanceFilterSchema(BaseModel):
    """Período consultado. O saldo de abertura soma todo o histórico anterior."""

    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date
    account_id: UUID | None = None

    @model_validator(mode="after")
    def validate_period(self) -> "BalanceFilterSchema":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class AccountBalanceSchema(BaseModel):
    """Saldo de uma conta num período, sempre a partir das efetivadas."""

    model_config = ConfigDict(from_attributes=True)

    account_id: UUID
    account_name: str
    currency: str = "BRL"
    opening_balance: Decimal
    inflow: Decimal
    outflow: Decimal
    closing_balance: Decimal


class BalanceSummarySchema(BaseModel):
    start_date: date
    end_date: date
    accounts: list[AccountBalanceSchema] = Field(default_factory=list)
    opening_balance: Decimal = Decimal("0.00")
    inflow: Decimal = Decimal("0.00")
    outflow: Decimal = Decimal("0.00")
    closing_balance: Decimal = Decimal("0.00")
