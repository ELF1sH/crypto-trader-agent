"""The newest market tick and engine status, as the API process knows them."""

from datetime import datetime, timedelta
from decimal import Decimal

from exchange.services.errors import PricesStaleError
from exchange.services.events import EngineStatus, EngineStatusChanged, Event, MarketTick
from exchange.services.ports import Clock

STALE_AFTER = timedelta(seconds=10)


class LiveMarket:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._tick: MarketTick | None = None
        self._tick_received_at: datetime | None = None
        self._engine_status: EngineStatus | None = None
        self._status_received_at: datetime | None = None

    def apply(self, event: Event) -> None:
        now = self._clock.now()
        if isinstance(event, MarketTick):
            self._tick = event
            self._tick_received_at = now
        elif isinstance(event, EngineStatusChanged):
            self._engine_status = event.status
            self._status_received_at = now

    @property
    def tick(self) -> MarketTick | None:
        return self._tick

    @property
    def mark_price(self) -> Decimal | None:
        """Only while it is fresh. Older prices are read from the database."""
        return self._tick.mark_price if self._tick and not self.is_stale else None

    @property
    def price_age(self) -> timedelta | None:
        if self._tick is None or self._tick_received_at is None:
            return None
        # The arrival time guards against a clock that is behind Binance's.
        age = self._clock.now() - min(self._tick.time, self._tick_received_at)
        return max(age, timedelta(0))

    @property
    def is_stale(self) -> bool:
        age = self.price_age
        return age is None or age > STALE_AFTER

    @property
    def status(self) -> EngineStatus:
        received = self._status_received_at
        if (
            self._engine_status is None
            or received is None
            or self._clock.now() - received > STALE_AFTER
        ):
            return EngineStatus.STALE
        if self._engine_status is EngineStatus.LIVE and self.is_stale:
            return EngineStatus.STALE
        return self._engine_status

    def require_live(self) -> MarketTick:
        """New orders are accepted only while prices are fresh and nothing is being recovered."""
        status = self.status
        if status is EngineStatus.RECOVERING:
            raise PricesStaleError("The engine is recovering. New orders are rejected.")
        age = self.price_age
        if status is EngineStatus.STALE or self._tick is None or age is None:
            seconds = int(age.total_seconds()) if age is not None else None
            raise PricesStaleError(
                "No live prices yet. New orders are rejected."
                if seconds is None
                else f"No price for {seconds} seconds. New orders are rejected.",
                price_age_seconds=seconds,
            )
        return self._tick
