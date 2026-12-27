"""Tables, as described in docs/data-model.md."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from exchange.domain.types import (
    AccountStatus,
    LedgerEntryType,
    Liquidity,
    OrderAction,
    OrderStatus,
    OrderType,
    PositionSide,
    PositionStatus,
)

Amount = Annotated[Decimal, mapped_column(Numeric(20, 8))]
Rate = Annotated[Decimal, mapped_column(Numeric(12, 8))]
UuidKey = Annotated[uuid.UUID, mapped_column(primary_key=True)]
InstrumentKey = Annotated[
    int, mapped_column(SmallInteger, ForeignKey("instruments.id"), primary_key=True)
]


def pg_enum(enum: type[StrEnum], name: str) -> Enum:
    return Enum(enum, name=name, values_callable=lambda members: [m.value for m in members])


ORDER_STATUS = pg_enum(OrderStatus, "order_status")
POSITION_SIDE = pg_enum(PositionSide, "position_side")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy defines this attribute
        datetime: DateTime(timezone=True),
        str: Text(),
    }


# --- Accounts and trading ---------------------------------------------------------------------


class AccountRow(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("balance >= 0", name="balance_not_negative"),
        CheckConstraint("starting_balance > 0", name="starting_balance_positive"),
    )

    id: Mapped[UuidKey]
    name: Mapped[str] = mapped_column(unique=True)
    status: Mapped[AccountStatus] = mapped_column(pg_enum(AccountStatus, "account_status"))
    starting_balance: Mapped[Amount]
    balance: Mapped[Amount]
    last_reset_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class ApiKeyRow(Base):
    __tablename__ = "api_keys"

    id: Mapped[UuidKey]
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str]
    key_prefix: Mapped[str] = mapped_column(unique=True)
    key_hash: Mapped[str]
    created_at: Mapped[datetime]
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class EquitySnapshotRow(Base):
    __tablename__ = "equity_snapshots"

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    time: Mapped[datetime] = mapped_column(primary_key=True)
    balance: Mapped[Amount]
    unrealized_pnl: Mapped[Amount]
    equity: Mapped[Amount]


class OrderRow(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("account_id", "client_order_id"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("filled_quantity BETWEEN 0 AND quantity", name="filled_quantity_range"),
        CheckConstraint("reserved_margin >= 0", name="reserved_margin_not_negative"),
        CheckConstraint("limit_price > 0", name="limit_price_positive"),
        CheckConstraint("trigger_price > 0", name="trigger_price_positive"),
        CheckConstraint(
            "(type = 'limit') = (limit_price IS NOT NULL)", name="limit_price_matches_type"
        ),
        CheckConstraint(
            "(type IN ('stop_loss', 'take_profit')) = (trigger_price IS NOT NULL)",
            name="trigger_price_matches_type",
        ),
        CheckConstraint("leverage BETWEEN 1 AND 20", name="leverage_range"),
        CheckConstraint(
            "(action = 'open') = (leverage IS NOT NULL)", name="leverage_matches_action"
        ),
        Index(
            "ix_orders_unfinished",
            "status",
            "account_id",
            postgresql_where=text("status IN ('pending', 'open', 'partially_filled')"),
        ),
        Index("ix_orders_account_id_created_at", "account_id", "created_at", "id"),
    )

    id: Mapped[UuidKey]
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    instrument_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("instruments.id"))
    position_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("positions.id"))
    client_order_id: Mapped[str | None]
    position_side: Mapped[PositionSide] = mapped_column(POSITION_SIDE)
    action: Mapped[OrderAction] = mapped_column(pg_enum(OrderAction, "order_action"))
    type: Mapped[OrderType] = mapped_column(pg_enum(OrderType, "order_type"))
    status: Mapped[OrderStatus] = mapped_column(ORDER_STATUS)
    quantity: Mapped[Amount]
    leverage: Mapped[int | None] = mapped_column(SmallInteger)
    filled_quantity: Mapped[Amount]
    limit_price: Mapped[Amount | None]
    trigger_price: Mapped[Amount | None]
    reserved_margin: Mapped[Amount]
    reject_reason: Mapped[str | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class PositionRow(Base):
    __tablename__ = "positions"
    __table_args__ = (
        CheckConstraint("(status = 'open') = (quantity > 0)", name="quantity_matches_status"),
        CheckConstraint("quantity >= 0", name="quantity_not_negative"),
        CheckConstraint("entry_price > 0", name="entry_price_positive"),
        CheckConstraint("margin >= 0", name="margin_not_negative"),
        CheckConstraint("liquidation_price >= 0", name="liquidation_price_not_negative"),
        CheckConstraint("leverage BETWEEN 1 AND 20", name="leverage_range"),
        CheckConstraint("(status = 'open') = (closed_at IS NULL)", name="closed_at_matches_status"),
        Index(
            "uq_positions_open",
            "account_id",
            "instrument_id",
            "side",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_positions_account_id_opened_at", "account_id", "opened_at", "id"),
    )

    id: Mapped[UuidKey]
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    instrument_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("instruments.id"))
    side: Mapped[PositionSide] = mapped_column(POSITION_SIDE)
    status: Mapped[PositionStatus] = mapped_column(pg_enum(PositionStatus, "position_status"))
    quantity: Mapped[Amount]
    entry_price: Mapped[Amount]
    leverage: Mapped[Amount]
    margin: Mapped[Amount]
    liquidation_price: Mapped[Amount]
    realized_pnl: Mapped[Amount]
    opened_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]


class TradeRow(Base):
    __tablename__ = "trades"
    __table_args__ = (
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("fee >= 0", name="fee_not_negative"),
        Index("ix_trades_position_id_executed_at", "position_id", "executed_at", "id"),
    )

    id: Mapped[UuidKey]
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    position_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("positions.id"))
    price: Mapped[Amount]
    quantity: Mapped[Amount]
    liquidity: Mapped[Liquidity] = mapped_column(pg_enum(Liquidity, "liquidity"))
    fee: Mapped[Amount]
    realized_pnl: Mapped[Amount]
    is_recovered: Mapped[bool]
    executed_at: Mapped[datetime]


class LedgerEntryRow(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("balance_after >= 0", name="balance_after_not_negative"),
        CheckConstraint(
            "(type = 'funding') = (funding_time IS NOT NULL)", name="funding_time_matches_type"
        ),
        Index(
            "uq_ledger_entries_funding",
            "position_id",
            "funding_time",
            unique=True,
            postgresql_where=text("type = 'funding'"),
        ),
        Index("ix_ledger_entries_account_id_id", "account_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    trade_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trades.id"))
    position_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("positions.id"))
    type: Mapped[LedgerEntryType] = mapped_column(pg_enum(LedgerEntryType, "ledger_entry_type"))
    amount: Mapped[Amount]
    balance_after: Mapped[Amount]
    funding_time: Mapped[datetime | None]
    created_at: Mapped[datetime]


class InstrumentRow(Base):
    __tablename__ = "instruments"
    __table_args__ = (
        CheckConstraint("price_step > 0 AND quantity_step > 0", name="steps_positive"),
        CheckConstraint("max_leverage BETWEEN 1 AND 20", name="max_leverage_range"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(unique=True)
    price_step: Mapped[Amount]
    quantity_step: Mapped[Amount]
    min_order_value: Mapped[Amount]
    max_leverage: Mapped[int] = mapped_column(SmallInteger)
    maker_fee_rate: Mapped[Rate]
    taker_fee_rate: Mapped[Rate]
    maintenance_margin_rate: Mapped[Rate]
    is_active: Mapped[bool]


# --- Market data ------------------------------------------------------------------------------


class CandleRow(Base):
    __tablename__ = "candles_1m"
    __table_args__ = (CheckConstraint("low > 0 AND high >= low", name="prices_valid"),)

    instrument_id: Mapped[InstrumentKey]
    open_time: Mapped[datetime] = mapped_column(primary_key=True)
    open: Mapped[Amount]
    high: Mapped[Amount]
    low: Mapped[Amount]
    close: Mapped[Amount]
    volume: Mapped[Amount]
    quote_volume: Mapped[Amount]
    trade_count: Mapped[int] = mapped_column(Integer)
    taker_buy_volume: Mapped[Amount]
    taker_buy_quote_volume: Mapped[Amount]


class MarkCandleRow(Base):
    __tablename__ = "mark_candles_1m"
    __table_args__ = (CheckConstraint("low > 0 AND high >= low", name="prices_valid"),)

    instrument_id: Mapped[InstrumentKey]
    open_time: Mapped[datetime] = mapped_column(primary_key=True)
    open: Mapped[Amount]
    high: Mapped[Amount]
    low: Mapped[Amount]
    close: Mapped[Amount]


class FundingRateRow(Base):
    __tablename__ = "funding_rates"

    instrument_id: Mapped[InstrumentKey]
    funding_time: Mapped[datetime] = mapped_column(primary_key=True)
    rate: Mapped[Rate]
    mark_price: Mapped[Amount | None]


class MarketMetricsRow(Base):
    __tablename__ = "market_metrics_5m"

    instrument_id: Mapped[InstrumentKey]
    time: Mapped[datetime] = mapped_column(primary_key=True)
    open_interest: Mapped[Amount | None]
    open_interest_value: Mapped[Amount | None]
    top_account_ratio: Mapped[Rate | None]
    top_position_ratio: Mapped[Rate | None]
    all_account_ratio: Mapped[Rate | None]
    taker_volume_ratio: Mapped[Rate | None]


class OrderBookSnapshotRow(Base):
    __tablename__ = "order_book_snapshots"

    instrument_id: Mapped[InstrumentKey]
    time: Mapped[datetime] = mapped_column(primary_key=True)
    bids: Mapped[list[Any]] = mapped_column(JSONB)
    asks: Mapped[list[Any]] = mapped_column(JSONB)


class EngineCheckpointRow(Base):
    __tablename__ = "engine_checkpoints"

    instrument_id: Mapped[InstrumentKey]
    task: Mapped[str] = mapped_column(primary_key=True)
    last_processed_at: Mapped[datetime]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class FearGreedRow(Base):
    __tablename__ = "fear_greed"
    __table_args__ = (CheckConstraint("value BETWEEN 0 AND 100", name="value_range"),)

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[int] = mapped_column(SmallInteger)
    classification: Mapped[str]
