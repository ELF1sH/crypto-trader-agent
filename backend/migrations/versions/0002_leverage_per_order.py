"""Leverage belongs to each opening order instead of the account.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("leverage", sa.SmallInteger(), nullable=True))
    # A position kept the leverage its orders had. The account could change it in between.
    op.execute("""
        UPDATE orders o SET leverage = coalesce(
            (SELECT p.leverage FROM positions p WHERE p.id = o.position_id),
            (SELECT a.leverage FROM accounts a WHERE a.id = o.account_id)
        )
        WHERE o.action = 'open'
    """)
    op.create_check_constraint(
        op.f("ck_orders_leverage_range"), "orders", "leverage BETWEEN 1 AND 20"
    )
    op.create_check_constraint(
        op.f("ck_orders_leverage_matches_action"),
        "orders",
        "(action = 'open') = (leverage IS NOT NULL)",
    )
    op.alter_column("positions", "leverage", type_=sa.Numeric(precision=20, scale=8))
    op.drop_constraint(op.f("ck_accounts_leverage_range"), "accounts", type_="check")
    op.drop_column("accounts", "leverage")


def downgrade() -> None:
    """Accounts get the leverage of their newest opening order, or 20 without one."""
    op.add_column("accounts", sa.Column("leverage", sa.SmallInteger(), nullable=True))
    op.execute("""
        UPDATE accounts a SET leverage = coalesce(
            (SELECT o.leverage FROM orders o WHERE o.account_id = a.id AND o.action = 'open'
             ORDER BY o.created_at DESC, o.id DESC LIMIT 1),
            20
        )
    """)
    op.alter_column("accounts", "leverage", nullable=False)
    op.create_check_constraint(
        op.f("ck_accounts_leverage_range"), "accounts", "leverage BETWEEN 1 AND 20"
    )
    op.alter_column("positions", "leverage", type_=sa.SmallInteger())
    op.drop_constraint(op.f("ck_orders_leverage_matches_action"), "orders", type_="check")
    op.drop_constraint(op.f("ck_orders_leverage_range"), "orders", type_="check")
    op.drop_column("orders", "leverage")
