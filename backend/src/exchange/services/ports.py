"""What the services need from the outside. Adapters implement these interfaces."""

from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Iterable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from exchange.domain.candles import Candle, Interval
from exchange.domain.entities import Account, LedgerEntry, Order, Position, Trade
from exchange.domain.market import Instrument, OrderBook
from exchange.domain.trading_account import TradingAccount
from exchange.domain.types import (
    LedgerEntryType,
    OrderAction,
    OrderStatus,
    OrderType,
    PositionSide,
    PositionStatus,
)
from exchange.services.events import Event

type IdFactory = Callable[[], UUID]
type TimeRange = tuple[datetime, datetime]
"""First and last missing time, both included."""
type PageKey = tuple[datetime, UUID]


class Clock(Protocol):
    def now(self) -> datetime: ...


# --- Records ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApiKey:
    id: UUID
    account_id: UUID
    name: str
    prefix: str
    key_hash: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FundingRate:
    funding_time: datetime
    rate: Decimal
    mark_price: Decimal | None


@dataclass(frozen=True, slots=True)
class MarketMetrics:
    time: datetime
    open_interest: Decimal | None = None
    open_interest_value: Decimal | None = None
    top_account_ratio: Decimal | None = None
    top_position_ratio: Decimal | None = None
    all_account_ratio: Decimal | None = None
    taker_volume_ratio: Decimal | None = None


@dataclass(frozen=True, slots=True)
class BookSnapshot:
    time: datetime
    book: OrderBook


@dataclass(frozen=True, slots=True)
class FearGreed:
    date: date
    value: int
    classification: str


@dataclass(frozen=True, slots=True)
class EquitySnapshot:
    account_id: UUID
    time: datetime
    balance: Decimal
    unrealized_pnl: Decimal
    equity: Decimal


@dataclass(frozen=True, slots=True)
class SavedLedgerEntry:
    id: int
    entry: LedgerEntry


@dataclass(frozen=True, slots=True)
class SavedTrade:
    """A trade, with what its order was for."""

    trade: Trade
    position_side: PositionSide
    action: OrderAction
    order_type: OrderType

    @property
    def id(self) -> UUID:
        return self.trade.id


@dataclass(frozen=True, slots=True)
class HeldPosition:
    """A position with the quantity it had at an earlier moment."""

    position: Position
    quantity: Decimal


class SeriesName(StrEnum):
    """Tables that hold one row per time step."""

    CANDLES = "candles_1m"
    MARK_CANDLES = "mark_candles_1m"
    METRICS = "market_metrics_5m"


# --- Storage ----------------------------------------------------------------------------------


class AccountRepository(Protocol):
    async def add(self, account: Account) -> None: ...
    async def save(self, account: Account) -> None: ...
    async def get(self, account_id: UUID) -> Account | None: ...
    async def lock(self, account_id: UUID) -> Account | None: ...
    async def list_all(self) -> list[Account]: ...
    async def name_exists(self, name: str) -> bool: ...
    async def is_empty(self, account_id: UUID) -> bool:
        """No open positions and no unfinished orders."""
        ...

    async def add_ledger(self, entries: Iterable[LedgerEntry]) -> None: ...
    async def add_key(self, key: ApiKey) -> None: ...
    async def find_key(self, prefix: str) -> ApiKey | None: ...
    async def list_keys(self, account_id: UUID) -> list[ApiKey]: ...
    async def revoke_keys(
        self, account_id: UUID, now: datetime, key_id: UUID | None = None
    ) -> list[UUID]: ...
    async def mark_key_used(self, key_id: UUID, now: datetime) -> None: ...
    async def add_equity_snapshots(self, snapshots: Sequence[EquitySnapshot]) -> None: ...


class TradingRepository(Protocol):
    async def lock_trading_account(self, account_id: UUID) -> TradingAccount | None:
        """Lock the account, then read its open positions and its accepted, unfinished orders."""
        ...

    async def read_trading_accounts(
        self, account_ids: Collection[UUID] | None = None
    ) -> list[TradingAccount]:
        """The same without a lock, for reading. None means every active account."""
        ...

    async def save(self, trading: TradingAccount) -> None: ...
    async def add_order(self, order: Order) -> None: ...
    async def save_order(self, order: Order) -> None: ...
    async def get_order(self, order_id: UUID) -> Order | None: ...
    async def find_order(self, account_id: UUID, client_order_id: str) -> Order | None: ...
    async def pending_orders(self) -> list[Order]: ...
    async def busy_account_ids(self) -> list[UUID]:
        """Accounts with open positions or accepted, unfinished orders."""
        ...

    async def held_at(self, instrument_id: int, time: datetime) -> list[HeldPosition]: ...
    async def funding_charged(
        self, position_ids: Collection[UUID], time: datetime
    ) -> set[UUID]: ...

    async def list_orders(
        self,
        account_id: UUID,
        *,
        limit: int,
        after: PageKey | None = None,
        statuses: Collection[OrderStatus] = (),
        types: Collection[OrderType] = (),
        side: PositionSide | None = None,
        ids: Collection[UUID] | None = None,
    ) -> list[Order]: ...
    async def list_positions(
        self,
        account_id: UUID,
        *,
        limit: int,
        after: PageKey | None = None,
        status: PositionStatus | None = None,
        ids: Collection[UUID] | None = None,
    ) -> list[Position]: ...
    async def list_trades(
        self,
        account_id: UUID,
        *,
        limit: int,
        after: PageKey | None = None,
        order_id: UUID | None = None,
        ids: Collection[UUID] | None = None,
        recovered_since: datetime | None = None,
    ) -> list[SavedTrade]: ...
    async def list_ledger(
        self, account_id: UUID, *, limit: int, after: int | None = None
    ) -> list[SavedLedgerEntry]: ...
    async def list_equity(
        self,
        account_id: UUID,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int | None,
        step: timedelta | None = None,
    ) -> list[EquitySnapshot]:
        """With a step, only the last snapshot of each interval of that length."""
        ...

    async def ledger_totals(
        self, account_id: UUID, since: datetime
    ) -> dict[LedgerEntryType, Decimal]: ...
    async def finished_results(self, account_id: UUID, since: datetime) -> list[Decimal]:
        """Net result of each finished position: profit, fees and funding together."""
        ...


class MarketRepository(Protocol):
    async def instrument(self, symbol: str) -> Instrument | None: ...
    async def instruments(self) -> list[Instrument]: ...

    # Every insert skips rows that already exist, and returns how many it added or completed.
    async def add_candles(self, instrument_id: int, candles: Sequence[Candle]) -> int: ...
    async def add_mark_candles(self, instrument_id: int, candles: Sequence[Candle]) -> int: ...
    async def add_funding_rates(self, instrument_id: int, rates: Sequence[FundingRate]) -> int: ...
    async def add_metrics(self, instrument_id: int, metrics: Sequence[MarketMetrics]) -> int: ...
    async def add_book_snapshot(self, instrument_id: int, snapshot: BookSnapshot) -> int: ...
    async def add_fear_greed(self, values: Sequence[FearGreed]) -> int: ...

    async def bounds(self, series: SeriesName, instrument_id: int) -> TimeRange | None: ...
    async def count(
        self, series: SeriesName, instrument_id: int, start: datetime, end: datetime
    ) -> int:
        """Rows from `start` up to, but not including, `end`."""
        ...

    async def missing(
        self, series: SeriesName, instrument_id: int, start: datetime, end: datetime
    ) -> list[TimeRange]:
        """Ranges without rows between `start` and `end`, both included."""
        ...

    async def candles(
        self,
        instrument_id: int,
        interval: Interval,
        *,
        mark: bool,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[Candle]:
        """Finished candles, oldest first. Without `start`, the latest ones."""
        ...

    async def funding_rates(
        self, instrument_id: int, *, start: datetime | None, end: datetime | None, limit: int
    ) -> list[FundingRate]: ...
    async def metrics(
        self, instrument_id: int, *, start: datetime | None, end: datetime | None, limit: int
    ) -> list[MarketMetrics]: ...
    async def book_snapshots(
        self, instrument_id: int, *, start: datetime | None, end: datetime | None, limit: int
    ) -> list[BookSnapshot]: ...
    async def fear_greed(
        self, *, start: date | None, end: date | None, limit: int
    ) -> list[FearGreed]: ...

    async def checkpoint(self, instrument_id: int, task: str) -> datetime | None: ...
    async def save_checkpoint(self, instrument_id: int, task: str, time: datetime) -> None:
        """Moves a checkpoint forward. It never moves back."""
        ...

    async def latest_times(self, instrument_id: int) -> dict[str, datetime | None]:
        """Time of the newest row of each kind of market data."""
        ...

    async def database_size(self) -> int: ...


class EventPublisher(Protocol):
    async def publish(self, event: Event) -> None: ...


class Transaction(Protocol):
    """Everything done through one transaction is saved together, or not at all."""

    @property
    def accounts(self) -> AccountRepository: ...
    @property
    def trading(self) -> TradingRepository: ...
    @property
    def market(self) -> MarketRepository: ...
    @property
    def events(self) -> EventPublisher:
        """Events published here are delivered only if the transaction is saved."""
        ...


class Storage(Protocol):
    def begin(self) -> AbstractAsyncContextManager[Transaction]:
        """Saves on a normal exit and undoes everything on an exception."""
        ...

    def read(self) -> AbstractAsyncContextManager[Transaction]:
        """A read-only view of one moment, so several queries always fit together."""
        ...


# --- Notifications ----------------------------------------------------------------------------


type EventHandler = Callable[[Event], Awaitable[None]]


class EventListener(Protocol):
    async def run(self, on_event: EventHandler, on_connect: Callable[[], Awaitable[None]]) -> None:
        """Listen until cancelled. `on_connect` runs after every connection, including the first."""
        ...


class EngineLock(Protocol):
    def hold(self) -> AbstractAsyncContextManager[Awaitable[None]]:
        """Only one engine can hold it. The result finishes if the lock is lost."""
        ...


# --- Market data sources ----------------------------------------------------------------------


class MarketDataSource(Protocol):
    """Finished data only. `start` and `end` are both included."""

    async def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]: ...
    async def mark_candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]: ...
    async def funding_rates(
        self, symbol: str, start: datetime, end: datetime
    ) -> list[FundingRate]: ...
    async def metrics(self, symbol: str, start: datetime, end: datetime) -> list[MarketMetrics]: ...


class FearGreedSource(Protocol):
    async def history(self) -> list[FearGreed]: ...


class MarketArchive(Protocol):
    """Files with past data, by month or by day. Returns None if a file does not exist."""

    async def candles(self, symbol: str, month: date) -> list[Candle] | None: ...
    async def mark_candles(self, symbol: str, month: date) -> list[Candle] | None: ...
    async def metrics(self, symbol: str, day: date) -> list[MarketMetrics] | None: ...


@dataclass(frozen=True, slots=True)
class LastPriceUpdate:
    price: Decimal
    time: datetime


@dataclass(frozen=True, slots=True)
class MarkPriceUpdate:
    price: Decimal
    time: datetime
    next_funding_time: datetime


@dataclass(frozen=True, slots=True)
class BookUpdate:
    book: OrderBook
    time: datetime


@dataclass(frozen=True, slots=True)
class CandleFinished:
    candle: Candle


@dataclass(frozen=True, slots=True)
class FeedInterrupted:
    """Some prices may have been missed around this moment."""


type FeedUpdate = LastPriceUpdate | MarkPriceUpdate | BookUpdate | CandleFinished | FeedInterrupted


class LiveFeed(Protocol):
    def updates(self, symbol: str) -> AsyncGenerator[FeedUpdate]:
        """Endless. Reconnects by itself and reports every interruption."""
        ...
