"""What the API believes about the engine, from its notifications alone."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from exchange.domain.market import BookLevel, OrderBook
from exchange.services.errors import PricesStaleError
from exchange.services.events import EngineStatus, EngineStatusChanged, MarketTick
from exchange.services.live import LiveMarket
from tests.fakes import FakeClock
from tests.unit.builders import NOW

LEVEL = (BookLevel(D(100), D(1)),)


def tick(clock: FakeClock) -> MarketTick:
    return MarketTick(1, clock.time, D(100), D(101), OrderBook(LEVEL, LEVEL))


def test_nothing_is_live_before_the_first_notifications() -> None:
    live = LiveMarket(FakeClock())
    assert (live.status, live.price_age, live.mark_price) == (EngineStatus.STALE, None, None)
    with pytest.raises(PricesStaleError):
        live.require_live()


def test_live_needs_a_fresh_status_and_a_fresh_price() -> None:
    clock = FakeClock()
    live = LiveMarket(clock)
    live.apply(EngineStatusChanged(EngineStatus.LIVE))
    assert live.status is EngineStatus.STALE, "no price yet"
    live.apply(tick(clock))
    assert live.status is EngineStatus.LIVE
    assert live.require_live().last_price == D(100)
    assert live.mark_price == D(101)

    clock.advance(seconds=10)
    assert live.status is EngineStatus.LIVE
    clock.advance(seconds=1)
    live.apply(tick(clock))
    assert live.status is EngineStatus.STALE, "the engine itself has been silent"
    live.apply(EngineStatusChanged(EngineStatus.LIVE))
    assert live.status is EngineStatus.LIVE

    clock.advance(seconds=11)
    live.apply(EngineStatusChanged(EngineStatus.LIVE))
    assert live.status is EngineStatus.STALE, "the price is too old"
    assert live.mark_price is None
    with pytest.raises(PricesStaleError):
        live.require_live()


def test_recovery_stops_new_orders_even_with_fresh_prices() -> None:
    clock = FakeClock()
    live = LiveMarket(clock)
    live.apply(tick(clock))
    live.apply(EngineStatusChanged(EngineStatus.RECOVERING))
    assert live.status is EngineStatus.RECOVERING
    with pytest.raises(PricesStaleError, match="recovering"):
        live.require_live()


def test_a_clock_that_is_behind_does_not_make_old_prices_look_new() -> None:
    clock = FakeClock()
    live = LiveMarket(clock)
    clock.time = NOW - timedelta(minutes=5)
    live.apply(MarketTick(1, NOW, D(100), D(100), OrderBook(LEVEL, LEVEL)))
    clock.advance(seconds=11)
    assert live.is_stale
