"""What clients send and receive. Every price, quantity and amount is a string."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
)

from exchange.services.accounts import AccountSummary
from exchange.services.events import EngineStatus, MarketTick
from exchange.services.ports import SavedLedgerEntry, SavedTrade
from exchange.services.types import (
    AccountStatus,
    BookLevel,
    LedgerEntryType,
    Liquidity,
    OrderAction,
    OrderStatus,
    OrderType,
    PositionSide,
    PositionStatus,
    RejectReason,
)


def _write(value: Decimal) -> str:
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _refuse_floats(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError('send numbers as strings, such as "0.1", so no precision is lost')
    return value


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


Number = Annotated[
    Decimal,
    PlainSerializer(_write, return_type=str),
    WithJsonSchema({"type": "string", "examples": ["100000.1"]}, mode="serialization"),
]
InputNumber = Annotated[
    Decimal,
    BeforeValidator(_refuse_floats),
    Field(max_digits=20, decimal_places=8, allow_inf_nan=False),
    WithJsonSchema({"type": "string", "examples": ["0.01"]}, mode="validation"),
]
Time = Annotated[AwareDatetime, AfterValidator(_to_utc)]
Name = Annotated[str, Field(min_length=1, max_length=100, pattern=r"\S")]


class Answer(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorBody(BaseModel):
    code: str = Field(examples=["prices_stale"])
    message: str = Field(examples=["No price for 14 seconds. New orders are rejected."])
    details: dict[str, Any] = {}


class ErrorOut(BaseModel):
    error: ErrorBody


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = Field(
        default=None, description="Pass it as `cursor` to get the next page. Empty on the last one."
    )


# --- Market -----------------------------------------------------------------------------------


class InstrumentOut(Answer):
    symbol: str
    price_step: Number
    quantity_step: Number
    min_order_value: Number
    max_leverage: int
    maker_fee_rate: Number
    taker_fee_rate: Number
    maintenance_margin_rate: Number
    is_active: bool


class TickerOut(BaseModel):
    symbol: str
    last_price: Number
    mark_price: Number
    best_bid: Number | None
    best_ask: Number | None
    time: datetime
    is_stale: bool

    @classmethod
    def build(cls, symbol: str, tick: MarketTick, *, is_stale: bool) -> Self:
        return cls(
            symbol=symbol,
            last_price=tick.last_price,
            mark_price=tick.mark_price,
            best_bid=tick.book.bids[0].price if tick.book.bids else None,
            best_ask=tick.book.asks[0].price if tick.book.asks else None,
            time=tick.time,
            is_stale=is_stale,
        )


type Level = tuple[Number, Number]


def _levels(levels: tuple[BookLevel, ...]) -> list[tuple[Decimal, Decimal]]:
    return [(level.price, level.quantity) for level in levels]


class OrderBookOut(BaseModel):
    symbol: str
    time: datetime
    bids: list[Level] = Field(description="Price and quantity, best price first")
    asks: list[Level] = Field(description="Price and quantity, best price first")

    @classmethod
    def build(
        cls, symbol: str, time: datetime, bids: tuple[BookLevel, ...], asks: tuple[BookLevel, ...]
    ) -> Self:
        return cls(symbol=symbol, time=time, bids=_levels(bids), asks=_levels(asks))


class CandleOut(Answer):
    open_time: datetime
    open: Number
    high: Number
    low: Number
    close: Number
    volume: Number | None = Field(description="In BTC. Empty for mark price candles")
    quote_volume: Number | None = Field(description="In USDT")
    trade_count: int | None
    taker_buy_volume: Number | None
    taker_buy_quote_volume: Number | None


class IndicatorsOut(BaseModel):
    times: list[datetime] = Field(description="Opening time of each candle")
    values: dict[str, list[Number | None]] = Field(
        description="One value for each time. Empty until there are enough candles"
    )


class FundingRateOut(Answer):
    funding_time: datetime
    rate: Number
    mark_price: Number | None


class MetricsOut(Answer):
    time: datetime
    open_interest: Number | None
    open_interest_value: Number | None
    top_account_ratio: Number | None
    top_position_ratio: Number | None
    all_account_ratio: Number | None
    taker_volume_ratio: Number | None


class FearGreedOut(Answer):
    date: date
    value: int
    classification: str


# --- Accounts and trading ---------------------------------------------------------------------


class MeOut(BaseModel):
    role: str = Field(examples=["account"], description="`admin` or `account`")
    account_id: UUID | None


class AccountOut(BaseModel):
    id: UUID
    name: str
    status: AccountStatus
    starting_balance: Number
    balance: Number = Field(description="All money in the account, including margin in use")
    free_balance: Number = Field(description="What new orders can use")
    margin_in_use: Number
    reserved_margin: Number = Field(description="Set aside for waiting limit orders")
    unrealized_pnl: Number
    equity: Number
    total_return: Number = Field(description="0.05 means 5%")
    created_at: datetime
    last_reset_at: datetime | None

    @classmethod
    def build(cls, summary: AccountSummary) -> Self:
        account = summary.account
        return cls(
            id=account.id,
            name=account.name,
            status=account.status,
            starting_balance=account.starting_balance,
            balance=account.balance,
            free_balance=summary.free_balance,
            margin_in_use=summary.margin_in_use,
            reserved_margin=summary.reserved_margin,
            unrealized_pnl=summary.unrealized_pnl,
            equity=summary.equity,
            total_return=summary.total_return,
            created_at=account.created_at,
            last_reset_at=account.last_reset_at,
        )


class AccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name = Field(examples=["momentum-agent"])
    starting_balance: Annotated[InputNumber, Field(gt=0, le=1_000_000_000)] = Decimal(10_000)


class AccountChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name


class OrderIn(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "client_order_id": "my-order-42",
                    "position_side": "long",
                    "action": "open",
                    "type": "limit",
                    "quantity": "0.010",
                    "leverage": 5,
                    "limit_price": "99500.00",
                }
            ]
        },
    )

    position_side: PositionSide
    action: OrderAction = Field(description="`open` also adds to a position")
    type: OrderType = Field(description="`liquidation` is used only by the engine")
    quantity: Annotated[InputNumber, Field(gt=0, le=1_000_000)] = Field(
        description="In BTC. A closing order larger than the position closes only what is left"
    )
    leverage: Annotated[int, Field(ge=1, le=20)] | None = Field(
        default=None, description="Required for `open`, and only for it. From 1 to 20"
    )
    limit_price: Annotated[InputNumber, Field(gt=0)] | None = Field(
        default=None, description="Only for `limit`"
    )
    trigger_price: Annotated[InputNumber, Field(gt=0)] | None = Field(
        default=None, description="Only for `stop_loss` and `take_profit`"
    )
    client_order_id: Annotated[str, Field(min_length=1, max_length=64)] | None = Field(
        default=None,
        description="Your own ID. Sending it again returns the first order, so retrying is safe",
    )
    symbol: str = "BTCUSDT"


class OrderOut(Answer):
    id: UUID
    client_order_id: str | None
    position_id: UUID | None
    position_side: PositionSide
    action: OrderAction
    type: OrderType
    status: OrderStatus
    quantity: Number
    leverage: int | None = Field(description="Empty for closing orders")
    filled_quantity: Number
    limit_price: Number | None
    trigger_price: Number | None
    reserved_margin: Number
    reject_reason: RejectReason | None
    created_at: datetime
    updated_at: datetime


class TradeOut(BaseModel):
    id: UUID
    order_id: UUID
    position_id: UUID
    position_side: PositionSide
    action: OrderAction
    order_type: OrderType
    price: Number
    quantity: Number
    liquidity: Liquidity
    fee: Number
    realized_pnl: Number
    is_recovered: bool = Field(description="Applied after an outage, not live")
    executed_at: datetime

    @classmethod
    def build(cls, saved: SavedTrade) -> Self:
        trade = saved.trade
        return cls(
            id=trade.id,
            order_id=trade.order_id,
            position_id=trade.position_id,
            position_side=saved.position_side,
            action=saved.action,
            order_type=saved.order_type,
            price=trade.price,
            quantity=trade.quantity,
            liquidity=trade.liquidity,
            fee=trade.fee,
            realized_pnl=trade.realized_pnl,
            is_recovered=trade.is_recovered,
            executed_at=trade.executed_at,
        )


class OrderDetailsOut(OrderOut):
    trades: list[TradeOut]


class PositionOut(Answer):
    id: UUID
    side: PositionSide
    status: PositionStatus
    quantity: Number = Field(description="What is still open")
    entry_price: Number
    leverage: Number = Field(description="Average of the orders that opened it")
    margin: Number
    liquidation_price: Number = Field(description="0 means it cannot be liquidated")
    realized_pnl: Number = Field(description="Before fees and funding")
    opened_at: datetime
    closed_at: datetime | None


class LedgerEntryOut(BaseModel):
    id: int
    type: LedgerEntryType
    amount: Number
    balance_after: Number
    trade_id: UUID | None
    position_id: UUID | None
    funding_time: datetime | None
    created_at: datetime

    @classmethod
    def build(cls, saved: SavedLedgerEntry) -> Self:
        entry = saved.entry
        return cls(
            id=saved.id,
            type=entry.type,
            amount=entry.amount,
            balance_after=entry.balance_after,
            trade_id=entry.trade_id,
            position_id=entry.position_id,
            funding_time=entry.funding_time,
            created_at=entry.created_at,
        )


class EquityOut(Answer):
    time: datetime
    balance: Number
    unrealized_pnl: Number
    equity: Number


class StatisticsOut(Answer):
    equity: Number
    total_return: Number = Field(description="0.05 means 5%")
    realized_pnl: Number
    fees: Number
    funding: Number = Field(description="Negative if more was paid than received")
    finished_positions: int
    winning_positions: int
    win_rate: Number | None = Field(description="Empty until a position has finished")
    largest_drop: Number = Field(description="0.25 means equity fell 25% from an earlier peak")


class ApiKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name = Field(examples=["laptop"])


class ApiKeyOut(Answer):
    id: UUID
    name: str
    prefix: str = Field(description="The first characters of the key, to recognize it")
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class NewApiKeyOut(ApiKeyOut):
    key: str = Field(description="The full key. It is shown only once, so save it now")


# --- System -----------------------------------------------------------------------------------


class StatusOut(BaseModel):
    status: EngineStatus
    price_age_seconds: float | None = Field(description="Empty until a first price arrives")


class DataAgeOut(BaseModel):
    name: str
    newest: datetime | None
    age_seconds: float | None
    missing_last_day: int | None = Field(description="Rows missing in the last 24 hours")


class DataHealthOut(BaseModel):
    status: EngineStatus
    data: list[DataAgeOut]
    database_bytes: int
    free_disk_bytes: int


class HealthOut(BaseModel):
    status: str = "ok"
