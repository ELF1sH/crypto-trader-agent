"""Collects market data and repairs gaps in it."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from exchange.domain.candles import MINUTE, Candle, floor_time
from exchange.domain.market import Instrument, OrderBook
from exchange.services.events import CandleSaved
from exchange.services.ports import (
    BookSnapshot,
    Clock,
    FearGreedSource,
    MarketDataSource,
    MarketMetrics,
    SeriesName,
    Storage,
    TimeRange,
    Transaction,
)

log = logging.getLogger(__name__)

FINISHED_AFTER = timedelta(seconds=2)
"""A minute counts as finished this long after its end, so its candle is surely final."""
SETTLED_AFTER = timedelta(minutes=10)
"""Data still missing after this long, although the source answered, does not exist."""
METRICS_AVAILABLE_FOR = timedelta(days=29)
METRICS_STEP = 5 * MINUTE
STEPS = {
    SeriesName.CANDLES: MINUTE,
    SeriesName.MARK_CANDLES: MINUTE,
    SeriesName.METRICS: METRICS_STEP,
}
CHUNK_ROWS = 1440
LONG_AGO = datetime(2010, 1, 1, tzinfo=UTC)
"""Before any of this data existed."""


def last_finished_minute(now: datetime) -> datetime:
    return floor_time(now - FINISHED_AFTER, MINUTE) - MINUTE


class MarketDataService:
    def __init__(
        self,
        storage: Storage,
        source: MarketDataSource,
        fear_greed: FearGreedSource,
        clock: Clock,
        instrument: Instrument,
    ) -> None:
        self._storage = storage
        self._source = source
        self._fear_greed = fear_greed
        self._clock = clock
        self._instrument = instrument
        self._unavailable: dict[SeriesName, set[datetime]] = {name: set() for name in SeriesName}

    # --- Live data -------------------------------------------------------------------------

    async def save_candle(self, candle: Candle) -> None:
        async with self._storage.begin() as tx:
            await self._add_series(tx, SeriesName.CANDLES, [candle])

    async def save_book(self, book: OrderBook, time: datetime) -> None:
        async with self._storage.begin() as tx:
            await tx.market.add_book_snapshot(self._instrument.id, BookSnapshot(time, book))
            await tx.market.save_checkpoint(self._instrument.id, "order_book_snapshots", time)

    # --- Gaps ------------------------------------------------------------------------------

    async def fill_recent_minutes(self) -> None:
        """Runs every minute. Brings mark price candles, and any candle the stream lost."""
        end = last_finished_minute(self._clock.now())
        for series in (SeriesName.CANDLES, SeriesName.MARK_CANDLES):
            await self.fill(series, end - 9 * MINUTE, end)

    async def fill_recent_metrics(self) -> None:
        end = floor_time(self._clock.now(), METRICS_STEP)
        await self.fill(SeriesName.METRICS, end - timedelta(hours=1), end)

    async def fill_all_gaps(self) -> None:
        """Runs on every start and every hour, over everything collected so far."""
        now = self._clock.now()
        ends = {
            SeriesName.CANDLES: last_finished_minute(now),
            SeriesName.MARK_CANDLES: last_finished_minute(now),
            SeriesName.METRICS: floor_time(now, METRICS_STEP) - METRICS_STEP,
        }
        for series, end in ends.items():
            async with self._storage.read() as tx:
                bounds = await tx.market.bounds(series, self._instrument.id)
            start = bounds[0] if bounds else end
            if series is SeriesName.METRICS:
                start = max(start, floor_time(now - METRICS_AVAILABLE_FOR, METRICS_STEP))
            await self.fill(series, start, end)
        async with self._storage.read() as tx:
            rates = await tx.market.funding_rates(
                self._instrument.id, start=LONG_AGO, end=None, limit=1
            )
        await self.update_funding_rates(since=rates[0].funding_time if rates else None)
        await self.update_fear_greed()

    async def fill(self, series: SeriesName, start: datetime, end: datetime) -> int:
        """Download what is missing between `start` and `end`, both included."""
        added = 0
        step = STEPS[series]
        end = floor_time(end, step)
        for first, last in await self._missing(series, start, end):
            while first <= last:
                chunk_end = min(last, first + step * (CHUNK_ROWS - 1))
                added += await self._fill_chunk(series, first, chunk_end)
                first = chunk_end + step
        return added

    async def _missing(self, series: SeriesName, start: datetime, end: datetime) -> list[TimeRange]:
        async with self._storage.read() as tx:
            ranges = await tx.market.missing(series, self._instrument.id, start, end)
        known = self._unavailable[series]
        return [
            (first, last)
            for first, last in ranges
            if not (known and all(time in known for time in self._times(series, first, last)))
        ]

    @staticmethod
    def _times(series: SeriesName, first: datetime, last: datetime) -> list[datetime]:
        step = STEPS[series]
        return [first + step * n for n in range((last - first) // step + 1)]

    async def _fill_chunk(self, series: SeriesName, first: datetime, last: datetime) -> int:
        symbol = self._instrument.symbol
        rows: Sequence[object]
        match series:
            case SeriesName.CANDLES:
                rows = await self._source.candles(symbol, first, last)
            case SeriesName.MARK_CANDLES:
                rows = await self._source.mark_candles(symbol, first, last)
            case SeriesName.METRICS:
                rows = await self._source.metrics(symbol, first, last)
        async with self._storage.begin() as tx:
            added = await self._add_series(tx, series, rows)
            still_missing = await tx.market.missing(series, self._instrument.id, first, last)
        settled = self._clock.now() - SETTLED_AFTER
        for start, end in still_missing:
            old = [time for time in self._times(series, start, end) if time < settled]
            if old:
                self._unavailable[series].update(old)
                log.warning(
                    "the source has no data",
                    extra={"series": series.value, "from": old[0], "to": old[-1]},
                )
        return added

    async def _add_series(self, tx: Transaction, series: SeriesName, rows: Sequence[object]) -> int:
        if not rows:
            return 0
        instrument_id = self._instrument.id
        candles = [row for row in rows if isinstance(row, Candle)]
        match series:
            case SeriesName.CANDLES:
                added = await tx.market.add_candles(instrument_id, candles)
                newest = max(candle.open_time for candle in candles)
                if added and newest >= self._clock.now() - 3 * MINUTE:
                    await tx.events.publish(CandleSaved(instrument_id, newest))
            case SeriesName.MARK_CANDLES:
                added = await tx.market.add_mark_candles(instrument_id, candles)
                newest = max(candle.open_time for candle in candles)
            case SeriesName.METRICS:
                metrics = [row for row in rows if isinstance(row, MarketMetrics)]
                added = await tx.market.add_metrics(instrument_id, metrics)
                newest = max(row.time for row in metrics)
        await tx.market.save_checkpoint(instrument_id, series.value, newest)
        return added

    # --- For outage recovery ---------------------------------------------------------------

    async def prepare_minutes(self, start: datetime, end: datetime) -> bool:
        """Make sure the candles of these minutes are saved. False means: try again later."""
        for series in (SeriesName.CANDLES, SeriesName.MARK_CANDLES):
            await self.fill(series, start, end)
            if await self._missing(series, start, end):
                return False
        return True

    # --- Rare data -------------------------------------------------------------------------

    async def update_funding_rates(self, since: datetime | None = None) -> int:
        """Rates of the last week, or since an earlier moment."""
        now = self._clock.now()
        instrument = self._instrument
        start = since or now - timedelta(days=7)
        rates = await self._source.funding_rates(instrument.symbol, start, now)
        if not rates:
            return 0
        async with self._storage.begin() as tx:
            added = await tx.market.add_funding_rates(instrument.id, rates)
            newest = max(rate.funding_time for rate in rates)
            await tx.market.save_checkpoint(instrument.id, "funding_rates", newest)
        return added

    async def fetch_funding_rate(self, funding_time: datetime) -> bool:
        """Whether the rate of this funding time is saved now."""
        await self.update_funding_rates()
        async with self._storage.read() as tx:
            found = await tx.market.funding_rates(
                self._instrument.id, start=funding_time, end=None, limit=1
            )
        return bool(found)

    async def update_fear_greed(self) -> int:
        """One request returns the whole history, so it is made only when a day is missing."""
        today = self._clock.now().date()
        async with self._storage.read() as tx:
            known = await tx.market.fear_greed(start=LONG_AGO.date(), end=None, limit=100_000)
        days = {value.date for value in known}
        if known and len(days) == (today - min(days)).days + 1:
            return 0
        values = await self._fear_greed.history()
        async with self._storage.begin() as tx:
            return await tx.market.add_fear_greed(values)
