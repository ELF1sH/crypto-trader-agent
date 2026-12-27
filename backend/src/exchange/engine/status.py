"""The engine's status, sent to the API on every change and once a second."""

import logging

from exchange.engine.market_state import MarketState
from exchange.services.events import EngineStatus, EngineStatusChanged, MarketTick
from exchange.services.ports import Storage

log = logging.getLogger(__name__)


class StatusReporter:
    def __init__(self, storage: Storage, market: MarketState, instrument_id: int) -> None:
        self._storage = storage
        self._market = market
        self._instrument_id = instrument_id
        self.status = EngineStatus.RECOVERING

    async def change(self, status: EngineStatus) -> None:
        if status is self.status:
            return
        log.info("engine status", extra={"status": status.value, "before": self.status.value})
        self.status = status
        async with self._storage.begin() as tx:
            await tx.events.publish(EngineStatusChanged(status))

    async def report(self) -> None:
        """Repeating the status shows the API that the engine is alive."""
        snapshot, time = self._market.peek(), self._market.oldest_time
        async with self._storage.begin() as tx:
            await tx.events.publish(EngineStatusChanged(self.status))
            if snapshot is not None and time is not None:
                await tx.events.publish(
                    MarketTick(
                        self._instrument_id,
                        time,
                        snapshot.last_price,
                        snapshot.mark_price,
                        snapshot.book,
                    )
                )
