from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.account.schema import AccountCreateSchema, AccountUpdateSchema
from app.models import AccountTypeEnum


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"color": "Blue"},
        {"name": "New name"},
        {"type": AccountTypeEnum.SAVINGS},
    ],
)
def test_update_accepts_omitted_name_and_type(payload):
    schema = AccountUpdateSchema.model_validate(payload)

    assert schema.model_dump(exclude_unset=True) == payload


@pytest.mark.parametrize("field", ["name", "type", "is_active"])
def test_update_rejects_explicit_null_for_non_nullable_fields(field):
    with pytest.raises(ValidationError):
        AccountUpdateSchema.model_validate({field: None})


def test_update_accepts_partial_omission_without_is_active():
    schema = AccountUpdateSchema.model_validate({"is_active": False})
    assert schema.is_active is False
    assert schema.model_dump(exclude_unset=True) == {"is_active": False}


def test_create_rejects_null_is_active():
    with pytest.raises(ValidationError):
        AccountCreateSchema.model_validate(
            {
                "name": "Principal",
                "type": AccountTypeEnum.CASH,
                "is_active": None,
            }
        )


@pytest.mark.parametrize(
    "payload",
    [{}, {"name": "New name"}, {"type": AccountTypeEnum.CASH}],
)
def test_create_still_requires_name_and_type(payload):
    with pytest.raises(ValidationError):
        AccountCreateSchema.model_validate(payload)


class TestInitialBalancePair:
    def test_create_accepts_a_zero_balance_without_a_date(self):
        schema = AccountCreateSchema.model_validate(
            {"name": "Principal", "type": AccountTypeEnum.CASH}
        )

        assert schema.initial_balance == 0
        assert schema.initial_balance_on is None

    def test_create_accepts_a_balance_with_its_date(self):
        schema = AccountCreateSchema.model_validate(
            {
                "name": "Principal",
                "type": AccountTypeEnum.CASH,
                "initial_balance": "1000.00",
                "initial_balance_on": "2026-01-01",
            }
        )

        assert schema.initial_balance == 1000
        assert schema.initial_balance_on == date(2026, 1, 1)

    def test_create_rejects_a_balance_without_a_date(self):
        # Sem a data não há como decidir se o valor entra na abertura do período.
        with pytest.raises(ValidationError):
            AccountCreateSchema.model_validate(
                {
                    "name": "Principal",
                    "type": AccountTypeEnum.CASH,
                    "initial_balance": "1000.00",
                }
            )

    def test_create_rejects_a_date_without_a_balance(self):
        with pytest.raises(ValidationError):
            AccountCreateSchema.model_validate(
                {
                    "name": "Principal",
                    "type": AccountTypeEnum.CASH,
                    "initial_balance_on": "2026-01-01",
                }
            )

    def test_update_accepts_either_field_alone(self):
        """O par é validado no service, contra o que já está gravado."""
        only_balance = AccountUpdateSchema.model_validate({"initial_balance": "500.00"})
        only_date = AccountUpdateSchema.model_validate(
            {"initial_balance_on": "2026-01-01"}
        )

        assert only_balance.initial_balance == 500
        assert only_date.initial_balance_on == date(2026, 1, 1)
