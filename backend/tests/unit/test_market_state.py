"""Live prices in memory: which prices count, and when they can be trusted."""

from datetime import timedelta
from decimal import Decimal as D

from exchange.domain.candles import MINUTE
from exchange.domain.market import BookLevel, OrderBook, PriceRange
from exchange.engine.market_state import MarketState
from exchange.services.ports import BookUpdate, FeedInterrupted, LastPriceUpdate, MarkPriceUpdate
from tests.fakes import FakeClock
from tests.unit.builders import NOW

LEVEL = (BookLevel(D(100), D(1)),)
BOOK = OrderBook(LEVEL, LEVEL)
FUNDING = NOW + timedelta(hours=4)


def filled(clock: FakeClock, price: str = "100") -> MarketState:
    market = MarketState(clock)
    update(market, clock, price)
    return market


def update(market: MarketState, clock: FakeClock, price: str) -> None:
    market.apply(LastPriceUpdate(D(price), clock.time))
    market.apply(MarkPriceUpdate(D(price), clock.time, FUNDING))
    market.apply(BookUpdate(BOOK, clock.time))


def test_nothing_is_known_until_every_part_has_arrived() -> None:
    clock = FakeClock()
    market = MarketState(clock)
    market.apply(LastPriceUpdate(D(100), NOW))
    market.apply(MarkPriceUpdate(D(100), NOW, FUNDING))
    assert market.peek() is None
    assert market.oldest_time is None
    assert not market.is_fresh
    market.apply(BookUpdate(BOOK, NOW))
    assert market.peek() is not None
    assert market.is_fresh


def test_every_price_since_the_last_look_counts() -> None:
    clock = FakeClock()
    market = filled(clock)
    for price in ("90", "120", "105"):
        update(market, clock, price)
    peeked, taken, again = market.peek(), market.take(), market.take()
    assert peeked is not None
    assert taken is not None
    assert again is not None
    assert peeked.last_range == taken.last_range == PriceRange(D(90), D(120))
    assert taken.mark_range == PriceRange(D(90), D(120))
    assert again.last_range == PriceRange(D(105), D(105))


def test_restart_forgets_earlier_prices() -> None:
    clock = FakeClock()
    market = filled(clock)
    update(market, clock, "50")
    update(market, clock, "100")
    snapshot = market.restart()
    assert snapshot is not None
    assert snapshot.last_range == snapshot.mark_range == PriceRange(D(100), D(100))


def test_older_updates_and_empty_books_are_ignored() -> None:
    clock = FakeClock()
    market = filled(clock)
    earlier = NOW - timedelta(seconds=1)
    market.apply(LastPriceUpdate(D(1), earlier))
    market.apply(MarkPriceUpdate(D(1), earlier, FUNDING))
    market.apply(BookUpdate(OrderBook((), LEVEL), NOW + timedelta(seconds=1)))
    snapshot = market.peek()
    assert snapshot is not None
    assert (snapshot.last_price, snapshot.mark_price, snapshot.book) == (D(100), D(100), BOOK)
    assert snapshot.last_range == PriceRange(D(100), D(100))


def test_one_silent_part_is_enough_to_be_stale() -> None:
    clock = FakeClock()
    market = filled(clock)
    clock.advance(seconds=10)
    assert market.is_fresh
    clock.advance(seconds=1)
    market.apply(LastPriceUpdate(D(100), clock.time))
    market.apply(MarkPriceUpdate(D(100), clock.time, FUNDING))
    assert not market.is_fresh, "the book is 11 seconds old"
    market.apply(BookUpdate(BOOK, clock.time))
    assert market.is_fresh


def test_a_clock_that_is_behind_does_not_hide_silence() -> None:
    clock = FakeClock(NOW - timedelta(minutes=5))
    market = MarketState(clock)
    market.apply(LastPriceUpdate(D(100), NOW))
    market.apply(MarkPriceUpdate(D(100), NOW, FUNDING))
    market.apply(BookUpdate(BOOK, NOW))
    clock.advance(seconds=11)
    assert not market.is_fresh


def test_only_a_long_pause_makes_minutes_uncertain() -> None:
    clock = FakeClock(NOW + timedelta(seconds=58))
    market = filled(clock)
    clock.advance(seconds=1)
    update(market, clock, "100")
    assert market.take_uncertain_minutes() == set()
    clock.advance(seconds=5)
    update(market, clock, "100")
    assert market.take_uncertain_minutes() == {NOW, NOW + MINUTE}
    assert market.take_uncertain_minutes() == set()
    market.apply(FeedInterrupted())
    assert market.take_uncertain_minutes() == {NOW + MINUTE}


def test_a_passed_funding_time_is_noticed_once_it_changes() -> None:
    clock = FakeClock()
    market = filled(clock)
    assert market.passed_funding_time is None
    clock.advance(seconds=1)
    market.apply(MarkPriceUpdate(D(100), clock.time, FUNDING + timedelta(hours=8)))
    assert market.passed_funding_time == FUNDING
