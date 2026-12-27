"""Stand-ins for the outside world."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from exchange.domain.candles import MINUTE, Candle
from exchange.services.errors import SourceError
from exchange.services.ports import FearGreed, FundingRate, MarketMetrics
from tests.unit.builders import NOW


class FakeClock:
    def __init__(self, time: datetime = NOW, *, ticking: bool = False) -> None:
        self.time = time
        self.ticking = ticking

    def now(self) -> datetime:
        """A ticking clock never shows the same time twice, like a real one."""
        if self.ticking:
            self.time += timedelta(microseconds=1)
        return self.time

    def advance(self, **parts: float) -> None:
        self.time += timedelta(**parts)


class FakeMarketSource:
    """Has a candle for every minute, except for the ones listed as unavailable."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.price = Decimal(100)
        self.special: dict[datetime, Candle] = {}
        self.special_marks: dict[datetime, Candle] = {}
        self.rates: list[FundingRate] = []
        self.unavailable: set[datetime] = set()
        self.down = False
        self.requests: list[tuple[str, datetime, datetime]] = []

    def _start(self, name: str, start: datetime, end: datetime) -> None:
        self.requests.append((name, start, end))
        if self.down:
            raise SourceError("the source is down")

    def _candles(
        self, start: datetime, end: datetime, special: dict[datetime, Candle]
    ) -> list[Candle]:
        newest = self.clock.now() - MINUTE
        times = [start + MINUTE * n for n in range((end - start) // MINUTE + 1)]
        price = self.price
        return [
            special.get(time)
            or Candle(time, price, price, price, price, Decimal(1), price, 1, Decimal(1), price)
            for time in times
            if time <= newest and time not in self.unavailable
        ]

    async def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        self._start("candles", start, end)
        return self._candles(start, end, self.special)

    async def mark_candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        self._start("mark_candles", start, end)
        return self._candles(start, end, self.special_marks)

    async def funding_rates(self, symbol: str, start: datetime, end: datetime) -> list[FundingRate]:
        self._start("funding_rates", start, end)
        return [rate for rate in self.rates if start <= rate.funding_time <= end]

    async def metrics(self, symbol: str, start: datetime, end: datetime) -> list[MarketMetrics]:
        self._start("metrics", start, end)
        one = Decimal(1)
        step = 5 * MINUTE
        times = [start + step * n for n in range((end - start) // step + 1)]
        return [MarketMetrics(time, one, one, one, one, one, one) for time in times]


class FakeFearGreedSource:
    def __init__(self) -> None:
        self.values: list[FearGreed] = []
        self.requests = 0

    async def history(self) -> list[FearGreed]:
        self.requests += 1
        return self.values


class FakeArchive:
    def __init__(self, months: dict[date, list[Candle]]) -> None:
        self.months = months
        self.requests: list[date] = []

    async def candles(self, symbol: str, month: date) -> list[Candle] | None:
        self.requests.append(month)
        return self.months.get(month)

    async def mark_candles(self, symbol: str, month: date) -> list[Candle] | None:
        return self.months.get(month)

    async def metrics(self, symbol: str, day: date) -> list[MarketMetrics] | None:
        return None
