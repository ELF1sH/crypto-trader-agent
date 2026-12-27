"""Reading trading history, statistics and market data."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from exchange.domain.candles import MINUTE, Candle, Interval, floor_time
from exchange.domain.entities import Account, Order
from exchange.domain.indicators import Indicator, Series, parse_indicator, rounded
from exchange.domain.market import Instrument
from exchange.domain.statistics import Statistics, calculate_statistics
from exchange.services.accounts import AccountService
from exchange.services.errors import InvalidRequestError, NotFoundError
from exchange.services.ports import Clock, EquitySnapshot, SavedTrade, SeriesName, Storage

EQUITY_STEP = 5 * MINUTE
MAX_INDICATORS = 10


@dataclass(frozen=True, slots=True)
class IndicatorSeries:
    times: list[datetime]
    values: dict[str, Series]


@dataclass(frozen=True, slots=True)
class DataAge:
    name: str
    newest: datetime | None
    age: timedelta | None
    missing_last_day: int | None
    """Rows missing in the last 24 hours. None where rows have no fixed schedule."""


@dataclass(frozen=True, slots=True)
class DataHealth:
    data: list[DataAge]
    database_bytes: int


class MarketQueries:
    def __init__(self, storage: Storage, clock: Clock) -> None:
        self._storage = storage
        self._clock = clock

    async def instrument(self, symbol: str) -> Instrument:
        async with self._storage.read() as tx:
            found = await tx.market.instrument(symbol)
        if found is None:
            raise NotFoundError(f"Unknown symbol: {symbol}.")
        return found

    async def candles(
        self,
        symbol: str,
        interval: Interval,
        *,
        mark: bool,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[Candle]:
        instrument = await self.instrument(symbol)
        async with self._storage.read() as tx:
            return await tx.market.candles(
                instrument.id, interval, mark=mark, start=start, end=end, limit=limit
            )

    async def indicators(
        self,
        symbol: str,
        interval: Interval,
        names: list[str],
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> IndicatorSeries:
        found = self._parse(names)
        shown = await self.candles(symbol, interval, mark=False, start=start, end=end, limit=limit)
        if not shown:
            return IndicatorSeries([], {})
        warm_up = max(indicator.warm_up for indicator in found)
        earlier = await self.candles(
            symbol,
            interval,
            mark=False,
            start=None,
            end=shown[0].open_time - interval.duration,
            limit=warm_up,
        )
        candles = earlier + shown
        values = {
            name: rounded(series[len(earlier) :])
            for indicator in found
            for name, series in indicator.calculate(candles).items()
        }
        return IndicatorSeries([candle.open_time for candle in shown], values)

    @staticmethod
    def _parse(names: list[str]) -> list[Indicator]:
        if not 1 <= len(names) <= MAX_INDICATORS:
            raise InvalidRequestError(f"Ask for 1 to {MAX_INDICATORS} indicators.", field="names")
        try:
            return [parse_indicator(name) for name in dict.fromkeys(names)]
        except ValueError as error:
            raise InvalidRequestError(str(error), field="names") from error

    async def data_health(self, symbol: str) -> DataHealth:
        instrument = await self.instrument(symbol)
        now = self._clock.now()
        async with self._storage.read() as tx:
            newest = await tx.market.latest_times(instrument.id)
            missing: dict[str, int] = {}
            for series, step in (
                (SeriesName.CANDLES, MINUTE),
                (SeriesName.MARK_CANDLES, MINUTE),
                (SeriesName.METRICS, 5 * MINUTE),
            ):
                # The newest rows may still be on their way.
                end = floor_time(now - 2 * step, step)
                start = end - timedelta(days=1) + step
                gaps = await tx.market.missing(series, instrument.id, start, end)
                missing[series.value] = sum((last - first) // step + 1 for first, last in gaps)
            size = await tx.market.database_size()
        return DataHealth(
            data=[
                DataAge(name, time, now - time if time else None, missing.get(name))
                for name, time in newest.items()
            ],
            database_bytes=size,
        )


class AccountQueries:
    def __init__(self, storage: Storage, accounts: AccountService) -> None:
        self._storage = storage
        self._accounts = accounts

    async def order(self, account_id: UUID, order_id: UUID) -> tuple[Order, list[SavedTrade]]:
        async with self._storage.read() as tx:
            order = await tx.trading.get_order(order_id)
            if order is None or order.account_id != account_id:
                raise NotFoundError("There is no such order.")
            trades = await tx.trading.list_trades(account_id, limit=10_000, order_id=order_id)
        return order, trades

    async def statistics(self, account_id: UUID) -> Statistics:
        async with self._storage.read() as tx:
            found = await tx.trading.read_trading_accounts([account_id])
            if not found:
                raise NotFoundError("There is no such account.")
            (trading,) = found
            account: Account = trading.account
            since = account.counted_since
            unrealized = trading.unrealized_pnl(await self._accounts.mark_price(tx))
            history = await tx.trading.list_equity(account_id, start=since, end=None, limit=None)
            return calculate_statistics(
                starting_balance=account.starting_balance,
                equity=account.balance + unrealized,
                totals=await tx.trading.ledger_totals(account_id, since),
                finished_results=await tx.trading.finished_results(account_id, since),
                equity_history=[snapshot.equity for snapshot in history],
            )


class EquityService:
    """Saves the equity of every active account every 5 minutes."""

    def __init__(self, storage: Storage, clock: Clock) -> None:
        self._storage = storage
        self._clock = clock

    async def save_snapshots(self, mark_price: Decimal) -> int:
        time = floor_time(self._clock.now(), EQUITY_STEP)
        async with self._storage.read() as tx:
            found = await tx.trading.read_trading_accounts()
        snapshots = []
        for trading in found:
            unrealized = trading.unrealized_pnl(mark_price)
            balance = trading.account.balance
            snapshots.append(
                EquitySnapshot(trading.account.id, time, balance, unrealized, balance + unrealized)
            )
        async with self._storage.begin() as tx:
            await tx.accounts.add_equity_snapshots(snapshots)
        return len(snapshots)
