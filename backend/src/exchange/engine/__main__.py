"""The engine process: python -m exchange.engine"""

import asyncio
import logging
import signal
from collections.abc import Awaitable
from datetime import timedelta
from pathlib import Path

from exchange.bootstrap import EngineParts, build_engine
from exchange.config import Settings
from exchange.engine.jobs import Jobs
from exchange.engine.market_state import MarketState
from exchange.engine.status import StatusReporter
from exchange.engine.trading_loop import TradingLoop
from exchange.log_setup import set_up_logging
from exchange.services.ports import Clock

log = logging.getLogger(__name__)

BEAT_EVERY = timedelta(seconds=5)


class EngineLockLostError(Exception):
    pass


class Heartbeat:
    """Shows Docker that the trading loop is still running. See exchange.engine.health."""

    def __init__(self, path: Path, clock: Clock) -> None:
        self._path = path
        self._clock = clock
        self._written = clock.now() - BEAT_EVERY

    def __call__(self) -> None:
        now = self._clock.now()
        if now - self._written >= BEAT_EVERY:
            self._path.write_text(now.isoformat())
            self._written = now


async def _fail_when_lost(lock: Awaitable[None]) -> None:
    await lock
    raise EngineLockLostError("another engine may start now, so this one stops")


async def run(parts: EngineParts, settings: Settings) -> None:
    market = MarketState(parts.clock)
    status = StatusReporter(parts.storage, market, parts.instrument.id)
    beat = Heartbeat(settings.heartbeat_file, parts.clock)
    loop = TradingLoop(market, status, parts.trading, parts.market_data, parts.clock, beat)
    jobs = Jobs(market, status, loop, parts.market_data, parts.equity, parts.clock)
    async with parts.lock.hold() as lock, asyncio.TaskGroup() as tasks:
        log.info("engine started", extra={"symbol": parts.instrument.symbol})
        tasks.create_task(_fail_when_lost(lock))
        tasks.create_task(parts.listener.run(loop.on_event, loop.on_connect))
        jobs.start(tasks, parts.feed, parts.instrument.symbol)
        tasks.create_task(loop.run())


async def main() -> None:
    settings = Settings()
    set_up_logging(settings.log_level)
    current = asyncio.current_task()
    if current is not None:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, current.cancel)
    try:
        async with build_engine(settings) as parts:
            await run(parts, settings)
    except asyncio.CancelledError:
        log.info("engine stopped")


if __name__ == "__main__":
    asyncio.run(main())
