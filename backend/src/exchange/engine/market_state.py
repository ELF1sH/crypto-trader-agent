"""Live prices in memory, with everything needed to judge whether they can be trusted."""

import asyncio
import logging
from datetime import datetime, timedelta
from decimal import Decimal

from exchange.services.live import STALE_AFTER
from exchange.services.ports import (
    BookUpdate,
    Clock,
    FeedInterrupted,
    FeedUpdate,
    LastPriceUpdate,
    MarkPriceUpdate,
)
from exchange.services.types import MINUTE, MarketSnapshot, PriceRange, floor_time

log = logging.getLogger(__name__)

LONGEST_PAUSE = timedelta(seconds=3)
"""The book and the mark price arrive at least every second. A longer pause may hide a price."""
CLOCK_TOLERANCE = timedelta(seconds=2)


class MarketState:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.changed = asyncio.Event()
        self._last: LastPriceUpdate | None = None
        self._mark: MarkPriceUpdate | None = None
        self._book: BookUpdate | None = None
        self._last_received = self._mark_received = self._book_received = clock.now()
        self._last_range: PriceRange | None = None
        self._mark_range: PriceRange | None = None
        self._uncertain: set[datetime] = set()
        self._clock_warned_at: datetime | None = None
        self.passed_funding_time: datetime | None = None

    # --- Input -----------------------------------------------------------------------------

    def apply(self, update: FeedUpdate) -> None:
        now = self._clock.now()
        match update:
            case LastPriceUpdate(price, time):
                if self._last is not None and time < self._last.time:
                    return
                self._last, self._last_received = update, now
                self._last_range = self._extend(self._last_range, price)
            case MarkPriceUpdate(price, time, next_funding_time):
                if self._mark is not None:
                    if time < self._mark.time:
                        return
                    self._note_pause(self._mark.time, time)
                    if next_funding_time > self._mark.next_funding_time:
                        self.passed_funding_time = self._mark.next_funding_time
                self._mark, self._mark_received = update, now
                self._mark_range = self._extend(self._mark_range, price)
                self._check_clock(time, now)
            case BookUpdate(book, time):
                if not book.bids or not book.asks:
                    return
                if self._book is not None:
                    if time < self._book.time:
                        return
                    self._note_pause(self._book.time, time)
                self._book, self._book_received = update, now
            case FeedInterrupted():
                self._uncertain.add(floor_time(now, MINUTE))
                return
            case _:
                return
        self.changed.set()

    @staticmethod
    def _extend(known: PriceRange | None, price: Decimal) -> PriceRange:
        if known is None:
            return PriceRange(price, price)
        return PriceRange(min(known.low, price), max(known.high, price))

    def _note_pause(self, before: datetime, after: datetime) -> None:
        if after - before > LONGEST_PAUSE:
            self._uncertain |= {floor_time(before, MINUTE), floor_time(after, MINUTE)}

    def _check_clock(self, time: datetime, now: datetime) -> None:
        difference = now - time
        recently = self._clock_warned_at and now - self._clock_warned_at < MINUTE
        if abs(difference) > CLOCK_TOLERANCE and not recently:
            self._clock_warned_at = now
            log.warning(
                "this computer's clock and Binance's differ, or the connection is slow",
                extra={"seconds": difference.total_seconds()},
            )

    # --- Output ----------------------------------------------------------------------------

    @property
    def oldest_time(self) -> datetime | None:
        """Time of the oldest of the last price, the mark price and the book."""
        if self._last is None or self._mark is None or self._book is None:
            return None
        return min(self._last.time, self._mark.time, self._book.time)

    @property
    def covered_until(self) -> datetime | None:
        """No price before this moment is still on its way."""
        if self._mark is None or self._book is None:
            return None
        return min(self._mark.time, self._book.time)

    @property
    def is_fresh(self) -> bool:
        oldest = self.oldest_time
        if oldest is None:
            return False
        received = min(self._last_received, self._mark_received, self._book_received)
        return self._clock.now() - min(oldest, received) <= STALE_AFTER

    def peek(self) -> MarketSnapshot | None:
        """The current market, without touching the price ranges."""
        if self._last is None or self._mark is None or self._book is None:
            return None
        last, mark = self._last.price, self._mark.price
        return MarketSnapshot(
            last_price=last,
            mark_price=mark,
            book=self._book.book,
            last_range=self._last_range or PriceRange(last, last),
            mark_range=self._mark_range or PriceRange(mark, mark),
        )

    def take(self) -> MarketSnapshot | None:
        """The current market with every price since the previous call."""
        snapshot = self.peek()
        self.changed.clear()
        if snapshot is not None:
            self._last_range = PriceRange(snapshot.last_price, snapshot.last_price)
            self._mark_range = PriceRange(snapshot.mark_price, snapshot.mark_price)
        return snapshot

    def restart(self) -> MarketSnapshot | None:
        """Forget earlier prices. Outage recovery has dealt with them."""
        self.take()
        return self.peek()

    def take_uncertain_minutes(self) -> set[datetime]:
        """Minutes in which a price may have been missed."""
        found, self._uncertain = self._uncertain, set()
        return found
