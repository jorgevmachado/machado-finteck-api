from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from app.domain.account.schema import AccountBalanceSchema, BalanceSummarySchema


@dataclass(frozen=True, slots=True)
class BalanceMovement:
    """Somas que o banco devolve para uma conta num período.

    `prior` é o líquido de tudo efetivado antes do período (entradas menos
    saídas); `inflow` e `outflow` são o movimento dentro dele. O saldo inicial
    da conta entra na aritmética pura, não no SQL, porque a decisão de quando
    ele vale depende da data consultada.
    """

    account_id: UUID
    account_name: str
    initial_balance: Decimal
    initial_balance_on: date | None
    prior: Decimal
    inflow: Decimal
    outflow: Decimal


def opening_balance(movement: BalanceMovement, start_date: date) -> Decimal:
    """Saldo com que a conta entra no período.

    O `initial_balance` só entra quando a data dele é anterior ao início do
    período: um saldo informado em 01/06 não pode aparecer na abertura de maio,
    ou o usuário veria dinheiro que ainda não existia.
    """
    opening = movement.prior
    if movement.initial_balance_on is not None and movement.initial_balance_on < start_date:
        opening += movement.initial_balance
    return opening


def account_balance(
    movement: BalanceMovement, start_date: date
) -> AccountBalanceSchema:
    """Fecha o saldo do período: abertura + entradas − saídas."""
    opening = opening_balance(movement, start_date)
    return AccountBalanceSchema(
        account_id=movement.account_id,
        account_name=movement.account_name,
        opening_balance=opening,
        inflow=movement.inflow,
        outflow=movement.outflow,
        closing_balance=opening + movement.inflow - movement.outflow,
    )


def summarize(
    balances: list[AccountBalanceSchema], *, start_date: date, end_date: date
) -> BalanceSummarySchema:
    """Consolida as contas num único total.

    Somar os fechamentos das contas é o mesmo que somar as aberturas mais os
    movimentos, então o total nunca diverge das linhas exibidas.
    """
    return BalanceSummarySchema(
        start_date=start_date,
        end_date=end_date,
        accounts=balances,
        opening_balance=sum(
            (balance.opening_balance for balance in balances), Decimal("0.00")
        ),
        inflow=sum((balance.inflow for balance in balances), Decimal("0.00")),
        outflow=sum((balance.outflow for balance in balances), Decimal("0.00")),
        closing_balance=sum(
            (balance.closing_balance for balance in balances), Decimal("0.00")
        ),
    )
