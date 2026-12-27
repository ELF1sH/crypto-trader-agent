"""Work on a schedule, next to the trading loop. A failed job is logged and runs again later."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from functools import partial

from exchange.engine.market_state import MarketState
from exchange.engine.status import StatusReporter
from exchange.engine.trading_loop import TradingLoop
from exchange.services.errors import SourceError
from exchange.services.market_data import MarketDataService
from exchange.services.ports import CandleFinished, Clock, LiveFeed
from exchange.services.queries import EQUITY_STEP, EquityService
from exchange.services.types import MINUTE, Candle, floor_time

log = logging.getLogger(__name__)

SECOND = timedelta(seconds=1)
BOOK_STEP = 10 * SECOND
HOUR = 60 * MINUTE


class Jobs:
    def __init__(
        self,
        market: MarketState,
        status: StatusReporter,
        loop: TradingLoop,
        market_data: MarketDataService,
        equity: EquityService,
        clock: Clock,
    ) -> None:
        self._market = market
        self._status = status
        self._loop = loop
        self._market_data = market_data
        self._equity = equity
        self._clock = clock
        self._finished_candles: asyncio.Queue[Candle] = asyncio.Queue()
        self._known_funding_time: datetime | None = None

    def start(self, tasks: asyncio.TaskGroup, feed: LiveFeed, symbol: str) -> None:
        tasks.create_task(self.read_feed(feed, symbol))
        tasks.create_task(self._save_candles())
        for step, offset, job in (
            (SECOND, 0, self._status.report),
            (BOOK_STEP, 0, self.save_book),
            (MINUTE, 3, self._market_data.fill_recent_minutes),
            (MINUTE, 20, self._market_data.fill_recent_metrics),
            (5 * SECOND, 0, self.fetch_funding),
            (EQUITY_STEP, 1, self.save_equity),
        ):
            tasks.create_task(self._repeat(step, offset * SECOND, job))
        tasks.create_task(self._repeat(HOUR, 30 * SECOND, self.check_gaps, at_once=True))

    # --- Live feed -------------------------------------------------------------------------

    async def read_feed(self, feed: LiveFeed, symbol: str) -> None:
        async for update in feed.updates(symbol):
            if isinstance(update, CandleFinished):
                self._finished_candles.put_nowait(update.candle)
            else:
                self._market.apply(update)

    async def _save_candles(self) -> None:
        while True:
            candle = await self._finished_candles.get()
            await self._attempt(partial(self._market_data.save_candle, candle))

    # --- Jobs ------------------------------------------------------------------------------

    async def save_book(self) -> None:
        snapshot = self._market.peek()
        if snapshot is not None and self._market.is_fresh:
            await self._market_data.save_book(
                snapshot.book, floor_time(self._clock.now(), BOOK_STEP)
            )

    async def save_equity(self) -> None:
        snapshot = self._market.peek()
        if snapshot is not None and self._market.is_fresh:
            await self._equity.save_snapshots(snapshot.mark_price)

    async def fetch_funding(self) -> None:
        """Binance publishes a rate shortly after its funding time. Ask until it is there."""
        expected = self._market.passed_funding_time
        if expected is None or expected == self._known_funding_time:
            return
        if await self._market_data.fetch_funding_rate(expected):
            self._known_funding_time = expected
            self._loop.expect_funding()

    async def check_gaps(self) -> None:
        await self._market_data.fill_all_gaps()
        self._loop.expect_funding()

    # --- Schedule --------------------------------------------------------------------------

    async def _repeat(
        self,
        step: timedelta,
        offset: timedelta,
        job: Callable[[], Awaitable[object]],
        *,
        at_once: bool = False,
    ) -> None:
        if at_once:
            await self._attempt(job)
        while True:
            upcoming = floor_time(self._clock.now() - offset, step) + step + offset
            # A sleep can end a little early. The job would then count for the previous step.
            while (left := (upcoming - self._clock.now()).total_seconds()) > 0:  # noqa: ASYNC110
                await asyncio.sleep(left)
            await self._attempt(job)

    @staticmethod
    async def _attempt(job: Callable[[], Awaitable[object]]) -> None:
        try:
            await job()
        except SourceError as error:
            log.warning("data source failed", extra={"error": str(error)})
        except Exception:
            log.exception("job failed")
