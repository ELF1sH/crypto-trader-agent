"""Loads all available history once. Running it again only adds what is missing."""

import asyncio
import calendar
import logging
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, date, datetime, timedelta

from exchange.domain.candles import Candle
from exchange.domain.market import Instrument
from exchange.services.market_data import (
    METRICS_AVAILABLE_FOR,
    MarketDataService,
    last_finished_minute,
)
from exchange.services.ports import Clock, MarketArchive, SeriesName, Storage

log = logging.getLogger(__name__)

FIRST_DATA = datetime(2019, 9, 1, tzinfo=UTC)
FIRST_ARCHIVE_MONTH = date(2019, 12, 1)
FIRST_METRICS_DAY = date(2020, 9, 1)
MONTHS_AT_ONCE = 3
DAYS_AT_ONCE = 8
MINUTES_PER_DAY = 1440
METRICS_PER_DAY = 288


def _start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _months(first: date, end: date) -> Iterator[date]:
    """First days of every month before the month of `end`."""
    month = first
    while (month.year, month.month) < (end.year, end.month):
        yield month
        month = (month + timedelta(days=31)).replace(day=1)


class HistoryService:
    def __init__(
        self,
        storage: Storage,
        archive: MarketArchive,
        market_data: MarketDataService,
        clock: Clock,
        instrument: Instrument,
    ) -> None:
        self._storage = storage
        self._archive = archive
        self._market_data = market_data
        self._clock = clock
        self._instrument = instrument

    async def load(self) -> dict[str, int]:
        """Returns how many rows were added to each table."""
        now = self._clock.now()
        today = now.date()
        added = {
            SeriesName.CANDLES.value: await self._load_candles(SeriesName.CANDLES, today),
            SeriesName.MARK_CANDLES.value: await self._load_candles(SeriesName.MARK_CANDLES, today),
            SeriesName.METRICS.value: await self._load_metrics(today),
        }
        # REST has what the archives lack: the first months, the current month and small gaps.
        end = last_finished_minute(self._clock.now())
        for series in (SeriesName.CANDLES, SeriesName.MARK_CANDLES):
            added[series.value] += await self._market_data.fill(series, FIRST_DATA, end)
        added[SeriesName.METRICS.value] += await self._market_data.fill(
            SeriesName.METRICS, _start(today) - METRICS_AVAILABLE_FOR + timedelta(days=1), end
        )
        added["funding_rates"] = await self._market_data.update_funding_rates(since=FIRST_DATA)
        added["fear_greed"] = await self._market_data.update_fear_greed()
        log.info("history loaded", extra={"added": added})
        return added

    async def _load_candles(self, series: SeriesName, today: date) -> int:
        read: Callable[[str, date], Awaitable[list[Candle] | None]] = (
            self._archive.mark_candles
            if series is SeriesName.MARK_CANDLES
            else self._archive.candles
        )

        async def load(month: date) -> int:
            days = calendar.monthrange(month.year, month.month)[1]
            if await self._is_complete(series, month, days, MINUTES_PER_DAY):
                return 0
            candles = await read(self._instrument.symbol, month)
            if not candles:
                return 0
            async with self._storage.begin() as tx:
                add = (
                    tx.market.add_mark_candles
                    if series is SeriesName.MARK_CANDLES
                    else tx.market.add_candles
                )
                added = await add(self._instrument.id, candles)
            log.info("month loaded", extra={"series": series, "month": str(month), "added": added})
            return added

        return await self._run(load, _months(FIRST_ARCHIVE_MONTH, today), MONTHS_AT_ONCE)

    async def _load_metrics(self, today: date) -> int:
        async def load(day: date) -> int:
            if await self._is_complete(SeriesName.METRICS, day, 1, METRICS_PER_DAY):
                return 0
            metrics = await self._archive.metrics(self._instrument.symbol, day)
            if not metrics:
                log.warning("no archive for this day", extra={"day": str(day)})
                return 0
            async with self._storage.begin() as tx:
                return await tx.market.add_metrics(self._instrument.id, metrics)

        days = (today - FIRST_METRICS_DAY).days
        return await self._run(
            load, (FIRST_METRICS_DAY + timedelta(days=n) for n in range(days)), DAYS_AT_ONCE
        )

    async def _is_complete(
        self, series: SeriesName, first: date, days: int, rows_per_day: int
    ) -> bool:
        start = _start(first)
        async with self._storage.read() as tx:
            found = await tx.market.count(
                series, self._instrument.id, start, start + timedelta(days=days)
            )
        return found == days * rows_per_day

    @staticmethod
    async def _run(
        load: Callable[[date], Awaitable[int]], parts: Iterator[date], at_once: int
    ) -> int:
        """Several workers take the next part until none is left."""

        async def work() -> int:
            return sum([await load(part) for part in parts])

        async with asyncio.TaskGroup() as group:
            workers = [group.create_task(work()) for _ in range(at_once)]
        return sum(worker.result() for worker in workers)
