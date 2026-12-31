"""account initial balance

Revision ID: 7a3c1d9e4f21
Revises: b7c2e41f8d90
Create Date: 2026-12-31 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a3c1d9e4f21"
down_revision: Union[str, Sequence[str], None] = "b7c2e41f8d90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Índice que sustenta a agregação do saldo: filtra por dono e por conta e soma
# por data de efetivação. Sem ele a consulta varre o histórico inteiro do usuário.
_BALANCE_INDEX = "ix_transactions_user_account_settled_on"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "accounts",
        sa.Column(
            "initial_balance",
            sa.Numeric(12, 2),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "accounts",
        sa.Column("initial_balance_on", sa.Date(), nullable=True),
    )
    op.create_index(
        _BALANCE_INDEX,
        "transactions",
        ["user_id", "account_id", "status", "settled_on"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(_BALANCE_INDEX, table_name="transactions")
    op.drop_column("accounts", "initial_balance_on")
    op.drop_column("accounts", "initial_balance")
