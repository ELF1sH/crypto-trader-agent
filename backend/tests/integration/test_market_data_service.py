from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import asyncpg
import pytest

from exchange.adapters.db.storage import SqlStorage
from exchange.domain.candles import MINUTE
from exchange.services.errors import SourceError
from exchange.services.history import HistoryService
from exchange.services.market_data import MarketDataService, last_finished_minute
from exchange.services.ports import FearGreed, FundingRate, SeriesName
from tests.fakes import FakeArchive, FakeClock, FakeFearGreedSource, FakeMarketSource
from tests.unit.builders import BTC, NOW


@pytest.fixture
def source(clock: FakeClock) -> FakeMarketSource:
    return FakeMarketSource(clock)


@pytest.fixture
def fear_greed() -> FakeFearGreedSource:
    return FakeFearGreedSource()


@pytest.fixture
def service(
    storage: SqlStorage, source: FakeMarketSource, fear_greed: FakeFearGreedSource, clock: FakeClock
) -> MarketDataService:
    return MarketDataService(storage, source, fear_greed, clock, BTC)


async def count(owner: asyncpg.Connection, table: str) -> int:
    return int(await owner.fetchval(f"SELECT count(*) FROM {table}"))


def test_a_minute_is_finished_two_seconds_after_its_end() -> None:
    assert last_finished_minute(NOW + timedelta(seconds=1)) == NOW - 2 * MINUTE
    assert last_finished_minute(NOW + timedelta(seconds=2)) == NOW - MINUTE


async def test_deleted_rows_come_back(
    service: MarketDataService, owner: asyncpg.Connection, clock: FakeClock
) -> None:
    clock.advance(seconds=5)
    start = NOW - 3000 * MINUTE
    assert await service.fill(SeriesName.CANDLES, start, NOW - MINUTE) == 3000
    await service.fill(SeriesName.MARK_CANDLES, start, NOW - MINUTE)
    await service.fill(SeriesName.METRICS, start, NOW)
    metrics = await count(owner, "market_metrics_5m")
    await owner.execute("DELETE FROM candles_1m WHERE open_time BETWEEN $1 AND $2",
                        start + 10 * MINUTE, start + 1700 * MINUTE)  # fmt: skip
    await owner.execute("DELETE FROM mark_candles_1m WHERE open_time = $1", start + 7 * MINUTE)
    await owner.execute("DELETE FROM market_metrics_5m WHERE time = $1", NOW - 100 * MINUTE)
    await owner.execute("UPDATE market_metrics_5m SET open_interest = NULL WHERE time = $1",
                        NOW - 200 * MINUTE)  # fmt: skip

    await service.fill_all_gaps()

    assert await count(owner, "candles_1m") == 3000
    assert await count(owner, "mark_candles_1m") == 3000
    assert await count(owner, "market_metrics_5m") == metrics
    empty = "market_metrics_5m WHERE open_interest IS NULL"
    assert await count(owner, empty) == 0


async def test_minutes_that_do_not_exist_are_asked_for_only_once(
    service: MarketDataService, source: FakeMarketSource, clock: FakeClock
) -> None:
    clock.advance(hours=1)
    source.unavailable = {NOW + 5 * MINUTE}
    await service.fill(SeriesName.CANDLES, NOW, NOW + 30 * MINUTE)
    asked = len(source.requests)
    await service.fill(SeriesName.CANDLES, NOW, NOW + 30 * MINUTE)
    assert len(source.requests) == asked


async def test_a_recent_missing_minute_makes_recovery_wait(
    service: MarketDataService, source: FakeMarketSource, clock: FakeClock
) -> None:
    clock.advance(minutes=1, seconds=3)
    source.unavailable = {NOW}
    assert not await service.prepare_minutes(NOW, NOW)
    source.unavailable = set()
    assert await service.prepare_minutes(NOW, NOW)
    source.down = True
    with pytest.raises(SourceError):
        await service.prepare_minutes(NOW - 5 * MINUTE, NOW)


async def test_fear_greed_is_asked_for_only_when_a_day_is_missing(
    service: MarketDataService, fear_greed: FakeFearGreedSource, clock: FakeClock
) -> None:
    today = clock.now().date()
    fear_greed.values = [FearGreed(today - timedelta(days=n), 20, "Fear") for n in range(3)]
    assert await service.update_fear_greed() == 3
    assert await service.update_fear_greed() == 0
    assert fear_greed.requests == 1
    clock.advance(days=1)
    await service.update_fear_greed()
    assert fear_greed.requests == 2


async def test_history_is_loaded_once(
    storage: SqlStorage,
    source: FakeMarketSource,
    service: MarketDataService,
    owner: asyncpg.Connection,
    clock: FakeClock,
) -> None:
    """Archives give one month. REST adds what comes before and after it."""
    clock.time = datetime(2020, 2, 2, 0, 0, 30, tzinfo=UTC)
    january = datetime(2020, 1, 1, tzinfo=UTC)
    clock_for_archive = FakeClock(clock.time)
    month = await FakeMarketSource(clock_for_archive).candles(
        "BTCUSDT", january, january + timedelta(days=31) - MINUTE
    )
    archive = FakeArchive({date(2020, 1, 1): month})
    source.rates = [FundingRate(january, D("0.0001"), D(100))]
    # Binance had nothing before the 20th of December.
    first = datetime(2019, 12, 20, tzinfo=UTC)
    days = (first - datetime(2019, 9, 1, tzinfo=UTC)).days
    source.unavailable = {first - n * MINUTE for n in range(1, days * 1440 + 1)}
    history = HistoryService(storage, archive, service, clock, BTC)

    added = await history.load()

    expected = (last_finished_minute(clock.now()) - first) // MINUTE + 1
    assert added["candles_1m"] == added["mark_candles_1m"] == expected
    assert added["funding_rates"] == 1
    assert await count(owner, "candles_1m") == expected
    assert not any(
        january <= start < january + timedelta(days=31)
        for name, start, _ in source.requests
        if name == "candles"
    )

    archive.requests.clear()
    assert set((await history.load()).values()) == {0}
    assert date(2020, 1, 1) not in archive.requests
