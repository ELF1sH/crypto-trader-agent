"""The heart of the engine: one task that recovers after an outage and then trades live.

Everything that changes an account happens here, one step at a time.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from exchange.engine.market_state import MarketState
from exchange.engine.status import StatusReporter
from exchange.services.errors import SourceError
from exchange.services.events import EngineStatus, Event, OrderCancelled, OrderCreated
from exchange.services.market_data import MarketDataService, last_finished_minute
from exchange.services.ports import Clock
from exchange.services.trading import TradingService
from exchange.services.types import MINUTE, MarketSnapshot, RejectReason, floor_time

log = logging.getLogger(__name__)

PENDING_CHECK = timedelta(seconds=3)
"""Orders are announced at once. This finds the ones whose notification was lost."""
MINUTES_AT_ONCE = 1440
RETRY_SECONDS = 3.0
IDLE_SECONDS = 0.5
BATCH_SECONDS = 0.02
"""Prices arrive in bursts. Waiting this long handles a burst in one step."""


class TradingLoop:
    def __init__(
        self,
        market: MarketState,
        status: StatusReporter,
        trading: TradingService,
        market_data: MarketDataService,
        clock: Clock,
        beat: Callable[[], None],
        *,
        retry_seconds: float = RETRY_SECONDS,
    ) -> None:
        self._market = market
        self._status = status
        self._trading = trading
        self._market_data = market_data
        self._clock = clock
        self._beat = beat
        self._retry_seconds = retry_seconds

        self._pending_expected = True
        self._funding_expected = True
        self._reload_all = False
        self._reload_accounts: set[UUID] = set()
        self._next_pending_check = clock.now()

        self._next_minute = floor_time(clock.now(), MINUTE)
        self._uncertain: set[datetime] = set()
        self._preparation: asyncio.Task[bool] | None = None
        self._next_preparation = clock.now()

    # --- Signals from other tasks ----------------------------------------------------------

    async def on_event(self, event: Event) -> None:
        if isinstance(event, OrderCreated):
            self._pending_expected = True
        elif isinstance(event, OrderCancelled):
            self._reload_accounts.add(event.account_id)
        self._market.changed.set()

    async def on_connect(self) -> None:
        """Notifications may have been lost, so look at everything again."""
        self._pending_expected = True
        self._reload_all = True
        self._market.changed.set()

    def expect_funding(self) -> None:
        self._funding_expected = True
        self._market.changed.set()

    # --- Main loop -------------------------------------------------------------------------

    async def run(self) -> None:
        reason = RejectReason.ENGINE_OFFLINE
        while True:
            self._beat()
            try:
                await self._recover(reason)
                reason = RejectReason.PRICES_STALE
                await self._trade()
            except Exception:
                # Usually the database is away. Recovery continues from the last saved minute.
                log.exception("trading interrupted")
                await asyncio.sleep(self._retry_seconds)
            finally:
                if self._preparation is not None:
                    self._preparation.cancel()
                    self._preparation = None

    # --- Recovery --------------------------------------------------------------------------

    async def _recover(self, reason: RejectReason) -> None:
        if reason is RejectReason.PRICES_STALE:
            await self._status.change(EngineStatus.STALE)
        await self._trading.reject_pending(reason)
        done = await self._trading.last_processed_minute(last_finished_minute(self._clock.now()))
        since = done + MINUTE
        recovered: set[UUID] = set()

        while True:
            self._beat()
            await self._trading.reject_pending(RejectReason.PRICES_STALE)
            target = last_finished_minute(self._clock.now())
            if done >= target:
                if self._market.is_fresh:
                    break
                await self._status.change(EngineStatus.STALE)
                await self._wait(1.0)
                continue
            if await self._trading.skip_if_idle(target):
                done = target
                continue
            target = min(target, done + MINUTES_AT_ONCE * MINUTE)
            if not await self._prepare(done + MINUTE, target):
                await self._status.change(EngineStatus.STALE)
                await asyncio.sleep(self._retry_seconds)
                continue
            await self._status.change(EngineStatus.RECOVERING)
            while done < target:
                done += MINUTE
                recovered |= await self._trading.replay_minute(done)
                self._beat()

        await self._trading.reload()
        self._reload_all = False
        snapshot = self._market.restart()
        if snapshot is not None:
            await self._trading.apply_market(snapshot)
        if recovered:
            log.info("recovery finished", extra={"accounts": len(recovered), "since": str(since)})
            await self._trading.announce_recovery(recovered, since)

        # Prices came back in the middle of a minute. It is checked again once it has finished.
        self._next_minute = done + MINUTE
        self._uncertain = {floor_time(self._clock.now(), MINUTE), self._next_minute}
        self._pending_expected = self._funding_expected = True
        await self._status.change(EngineStatus.LIVE)

    async def _prepare(self, start: datetime, end: datetime) -> bool:
        try:
            return await self._market_data.prepare_minutes(start, end)
        except SourceError as error:
            log.warning("missed minutes are not available yet", extra={"error": str(error)})
            return False

    # --- Live trading ----------------------------------------------------------------------

    async def _trade(self) -> None:
        """Returns when prices become stale."""
        while True:
            await self._wait(IDLE_SECONDS)
            self._beat()
            snapshot = self._market.take()
            if snapshot is None or not self._market.is_fresh:
                return
            await self._step(snapshot)
            await asyncio.sleep(BATCH_SECONDS)

    async def _step(self, snapshot: MarketSnapshot) -> None:
        if self._reload_all:
            self._reload_all = False
            self._reload_accounts.clear()
            await self._trading.reload()
        elif self._reload_accounts:
            accounts, self._reload_accounts = self._reload_accounts, set()
            await self._trading.reload(accounts)

        # Older orders first. New ones are checked against the same prices, so they never see a
        # price from before they were accepted.
        await self._trading.apply_market(snapshot)
        now = self._clock.now()
        if self._pending_expected or now >= self._next_pending_check:
            self._pending_expected = False
            self._next_pending_check = now + PENDING_CHECK
            await self._trading.process_pending(snapshot)
        if self._funding_expected:
            self._funding_expected = False
            await self._trading.charge_funding()
        await self._finish_minutes()

    async def _finish_minutes(self) -> None:
        self._uncertain |= self._market.take_uncertain_minutes()
        covered = self._market.covered_until
        last = last_finished_minute(self._clock.now())
        while self._next_minute <= last:
            minute = self._next_minute
            if covered is None or covered < minute + MINUTE:
                return
            if minute in self._uncertain:
                if not await self._check_again(minute):
                    return
            else:
                await self._trading.finish_minute(minute)
            self._next_minute = minute + MINUTE
            self._uncertain = {time for time in self._uncertain if time > minute}

    async def _check_again(self, minute: datetime) -> bool:
        """Replay a minute that live prices did not fully cover. Downloads in the background."""
        now = self._clock.now()
        if self._preparation is None:
            if now >= self._next_preparation:
                self._preparation = asyncio.create_task(self._prepare(minute, minute))
                self._preparation.add_done_callback(lambda _: self._market.changed.set())
            return False
        if not self._preparation.done():
            return False
        ready = self._preparation.result()
        self._preparation = None
        if not ready:
            self._next_preparation = now + timedelta(seconds=self._retry_seconds)
            return False
        recovered = await self._trading.replay_minute(minute)
        await self._trading.reload()
        if recovered:
            await self._trading.announce_recovery(recovered, minute)
        return True

    async def _wait(self, seconds: float) -> None:
        try:
            async with asyncio.timeout(seconds):
                await self._market.changed.wait()
        except TimeoutError:
            pass
        else:
            self._market.changed.clear()
