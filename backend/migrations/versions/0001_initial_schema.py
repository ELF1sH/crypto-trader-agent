"""Initial schema: all 15 tables, the rights of the application user, and BTCUSDT.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "exchange_app"
"""The user of the API and the engine. It has no right to delete anything."""

RIGHTS = {
    "SELECT": ["instruments"],
    "SELECT, INSERT": [
        "trades",
        "ledger_entries",
        "equity_snapshots",
        "candles_1m",
        "mark_candles_1m",
        "order_book_snapshots",
        "fear_greed",
    ],
    "SELECT, INSERT, UPDATE": [
        "accounts",
        "api_keys",
        "orders",
        "positions",
        "engine_checkpoints",
        "funding_rates",
        "market_metrics_5m",
    ],
}

TABLES = [
    "ledger_entries",
    "trades",
    "orders",
    "positions",
    "order_book_snapshots",
    "market_metrics_5m",
    "mark_candles_1m",
    "funding_rates",
    "equity_snapshots",
    "engine_checkpoints",
    "candles_1m",
    "api_keys",
    "instruments",
    "fear_greed",
    "accounts",
]

ENUMS = [
    "account_status",
    "ledger_entry_type",
    "liquidity",
    "order_action",
    "order_status",
    "order_type",
    "position_side",
    "position_status",
]


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Enum("active", "closed", name="account_status"), nullable=False),
        sa.Column("leverage", sa.SmallInteger(), nullable=False),
        sa.Column("starting_balance", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("balance", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("last_reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("balance >= 0", name=op.f("ck_accounts_balance_not_negative")),
        sa.CheckConstraint("leverage BETWEEN 1 AND 20", name=op.f("ck_accounts_leverage_range")),
        sa.CheckConstraint(
            "starting_balance > 0", name=op.f("ck_accounts_starting_balance_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        sa.UniqueConstraint("name", name=op.f("uq_accounts_name")),
    )
    op.create_table(
        "fear_greed",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("value", sa.SmallInteger(), nullable=False),
        sa.Column("classification", sa.Text(), nullable=False),
        sa.CheckConstraint("value BETWEEN 0 AND 100", name=op.f("ck_fear_greed_value_range")),
        sa.PrimaryKeyConstraint("date", name=op.f("pk_fear_greed")),
    )
    op.create_table(
        "instruments",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("price_step", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("quantity_step", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("min_order_value", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("max_leverage", sa.SmallInteger(), nullable=False),
        sa.Column("maker_fee_rate", sa.Numeric(precision=12, scale=8), nullable=False),
        sa.Column("taker_fee_rate", sa.Numeric(precision=12, scale=8), nullable=False),
        sa.Column("maintenance_margin_rate", sa.Numeric(precision=12, scale=8), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "max_leverage BETWEEN 1 AND 20", name=op.f("ck_instruments_max_leverage_range")
        ),
        sa.CheckConstraint(
            "price_step > 0 AND quantity_step > 0", name=op.f("ck_instruments_steps_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instruments")),
        sa.UniqueConstraint("symbol", name=op.f("uq_instruments_symbol")),
    )
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key_prefix", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_api_keys_account_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_keys")),
        sa.UniqueConstraint("key_prefix", name=op.f("uq_api_keys_key_prefix")),
    )
    op.create_index(op.f("ix_api_keys_account_id"), "api_keys", ["account_id"], unique=False)
    op.create_table(
        "candles_1m",
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("high", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("low", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("close", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("volume", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("quote_volume", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("trade_count", sa.Integer(), nullable=False),
        sa.Column("taker_buy_volume", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("taker_buy_quote_volume", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.CheckConstraint("low > 0 AND high >= low", name=op.f("ck_candles_1m_prices_valid")),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_candles_1m_instrument_id")
        ),
        sa.PrimaryKeyConstraint("instrument_id", "open_time", name=op.f("pk_candles_1m")),
    )
    op.create_table(
        "engine_checkpoints",
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("last_processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_engine_checkpoints_instrument_id")
        ),
        sa.PrimaryKeyConstraint("instrument_id", "task", name=op.f("pk_engine_checkpoints")),
    )
    op.create_table(
        "equity_snapshots",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("balance", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("unrealized_pnl", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("equity", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_equity_snapshots_account_id")
        ),
        sa.PrimaryKeyConstraint("account_id", "time", name=op.f("pk_equity_snapshots")),
    )
    op.create_table(
        "funding_rates",
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("funding_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rate", sa.Numeric(precision=12, scale=8), nullable=False),
        sa.Column("mark_price", sa.Numeric(precision=20, scale=8), nullable=True),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_funding_rates_instrument_id")
        ),
        sa.PrimaryKeyConstraint("instrument_id", "funding_time", name=op.f("pk_funding_rates")),
    )
    op.create_table(
        "mark_candles_1m",
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("high", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("low", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("close", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.CheckConstraint("low > 0 AND high >= low", name=op.f("ck_mark_candles_1m_prices_valid")),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_mark_candles_1m_instrument_id")
        ),
        sa.PrimaryKeyConstraint("instrument_id", "open_time", name=op.f("pk_mark_candles_1m")),
    )
    op.create_table(
        "market_metrics_5m",
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open_interest", sa.Numeric(precision=20, scale=8), nullable=True),
        sa.Column("open_interest_value", sa.Numeric(precision=20, scale=8), nullable=True),
        sa.Column("top_account_ratio", sa.Numeric(precision=12, scale=8), nullable=True),
        sa.Column("top_position_ratio", sa.Numeric(precision=12, scale=8), nullable=True),
        sa.Column("all_account_ratio", sa.Numeric(precision=12, scale=8), nullable=True),
        sa.Column("taker_volume_ratio", sa.Numeric(precision=12, scale=8), nullable=True),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_market_metrics_5m_instrument_id")
        ),
        sa.PrimaryKeyConstraint("instrument_id", "time", name=op.f("pk_market_metrics_5m")),
    )
    op.create_table(
        "order_book_snapshots",
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("asks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_order_book_snapshots_instrument_id"),
        ),
        sa.PrimaryKeyConstraint("instrument_id", "time", name=op.f("pk_order_book_snapshots")),
    )
    op.create_table(
        "positions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("side", sa.Enum("long", "short", name="position_side"), nullable=False),
        sa.Column(
            "status",
            sa.Enum("open", "closed", "liquidated", name="position_status"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("entry_price", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("leverage", sa.SmallInteger(), nullable=False),
        sa.Column("margin", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("liquidation_price", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'open') = (closed_at IS NULL)",
            name=op.f("ck_positions_closed_at_matches_status"),
        ),
        sa.CheckConstraint(
            "(status = 'open') = (quantity > 0)", name=op.f("ck_positions_quantity_matches_status")
        ),
        sa.CheckConstraint("entry_price > 0", name=op.f("ck_positions_entry_price_positive")),
        sa.CheckConstraint("leverage BETWEEN 1 AND 20", name=op.f("ck_positions_leverage_range")),
        sa.CheckConstraint(
            "liquidation_price >= 0", name=op.f("ck_positions_liquidation_price_not_negative")
        ),
        sa.CheckConstraint("margin >= 0", name=op.f("ck_positions_margin_not_negative")),
        sa.CheckConstraint("quantity >= 0", name=op.f("ck_positions_quantity_not_negative")),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_positions_account_id")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_positions_instrument_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_positions")),
    )
    op.create_index(
        "ix_positions_account_id_opened_at",
        "positions",
        ["account_id", "opened_at", "id"],
        unique=False,
    )
    op.create_index(
        "uq_positions_open",
        "positions",
        ["account_id", "instrument_id", "side"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("position_id", sa.Uuid(), nullable=True),
        sa.Column("client_order_id", sa.Text(), nullable=True),
        sa.Column(
            "position_side",
            postgresql.ENUM("long", "short", name="position_side", create_type=False),
            nullable=False,
        ),
        sa.Column("action", sa.Enum("open", "close", name="order_action"), nullable=False),
        sa.Column(
            "type",
            sa.Enum(
                "market", "limit", "stop_loss", "take_profit", "liquidation", name="order_type"
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "open",
                "partially_filled",
                "filled",
                "cancelled",
                "rejected",
                name="order_status",
            ),
            nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("filled_quantity", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("limit_price", sa.Numeric(precision=20, scale=8), nullable=True),
        sa.Column("trigger_price", sa.Numeric(precision=20, scale=8), nullable=True),
        sa.Column("reserved_margin", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(type = 'limit') = (limit_price IS NOT NULL)",
            name=op.f("ck_orders_limit_price_matches_type"),
        ),
        sa.CheckConstraint(
            "(type IN ('stop_loss', 'take_profit')) = (trigger_price IS NOT NULL)",
            name=op.f("ck_orders_trigger_price_matches_type"),
        ),
        sa.CheckConstraint(
            "filled_quantity BETWEEN 0 AND quantity", name=op.f("ck_orders_filled_quantity_range")
        ),
        sa.CheckConstraint("limit_price > 0", name=op.f("ck_orders_limit_price_positive")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_orders_quantity_positive")),
        sa.CheckConstraint(
            "reserved_margin >= 0", name=op.f("ck_orders_reserved_margin_not_negative")
        ),
        sa.CheckConstraint("trigger_price > 0", name=op.f("ck_orders_trigger_price_positive")),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name=op.f("fk_orders_account_id")),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_orders_instrument_id")
        ),
        sa.ForeignKeyConstraint(
            ["position_id"], ["positions.id"], name=op.f("fk_orders_position_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint(
            "account_id", "client_order_id", name=op.f("uq_orders_account_id_client_order_id")
        ),
    )
    op.create_index(
        "ix_orders_account_id_created_at",
        "orders",
        ["account_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_orders_unfinished",
        "orders",
        ["status", "account_id"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending', 'open', 'partially_filled')"),
    )
    op.create_table(
        "trades",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("position_id", sa.Uuid(), nullable=False),
        sa.Column("price", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("liquidity", sa.Enum("maker", "taker", name="liquidity"), nullable=False),
        sa.Column("fee", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("is_recovered", sa.Boolean(), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("fee >= 0", name=op.f("ck_trades_fee_not_negative")),
        sa.CheckConstraint("price > 0", name=op.f("ck_trades_price_positive")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_trades_quantity_positive")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_trades_order_id")),
        sa.ForeignKeyConstraint(
            ["position_id"], ["positions.id"], name=op.f("fk_trades_position_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trades")),
    )
    op.create_index(op.f("ix_trades_order_id"), "trades", ["order_id"], unique=False)
    op.create_index(
        "ix_trades_position_id_executed_at",
        "trades",
        ["position_id", "executed_at", "id"],
        unique=False,
    )
    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("trade_id", sa.Uuid(), nullable=True),
        sa.Column("position_id", sa.Uuid(), nullable=True),
        sa.Column(
            "type",
            sa.Enum("deposit", "fee", "realized_pnl", "funding", "reset", name="ledger_entry_type"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("funding_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(type = 'funding') = (funding_time IS NOT NULL)",
            name=op.f("ck_ledger_entries_funding_time_matches_type"),
        ),
        sa.CheckConstraint(
            "balance_after >= 0", name=op.f("ck_ledger_entries_balance_after_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_ledger_entries_account_id")
        ),
        sa.ForeignKeyConstraint(
            ["position_id"], ["positions.id"], name=op.f("fk_ledger_entries_position_id")
        ),
        sa.ForeignKeyConstraint(
            ["trade_id"], ["trades.id"], name=op.f("fk_ledger_entries_trade_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_entries")),
    )
    op.create_index(
        "ix_ledger_entries_account_id_id", "ledger_entries", ["account_id", "id"], unique=False
    )
    op.create_index(
        "uq_ledger_entries_funding",
        "ledger_entries",
        ["position_id", "funding_time"],
        unique=True,
        postgresql_where=sa.text("type = 'funding'"),
    )

    op.execute(
        sa.text("""
            INSERT INTO instruments (
                id, symbol, price_step, quantity_step, min_order_value, max_leverage,
                maker_fee_rate, taker_fee_rate, maintenance_margin_rate, is_active
            ) VALUES (1, 'BTCUSDT', 0.10, 0.001, 50, 20, 0.0002, 0.0005, 0.004, true)
        """)
    )

    # Docker creates this role with a password. Elsewhere it is created here, without a login.
    op.execute(f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} NOLOGIN;
            END IF;
        END $$
    """)
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    for rights, tables in RIGHTS.items():
        op.execute(f"GRANT {rights} ON {', '.join(tables)} TO {APP_ROLE}")


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    for enum in ENUMS:
        op.execute(f"DROP TYPE {enum}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
