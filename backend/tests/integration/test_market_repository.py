from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import asyncpg

from exchange.adapters.db.storage import SqlStorage
from exchange.domain.candles import MINUTE, Candle, Interval
from exchange.domain.market import OrderBook
from exchange.services.ports import (
    BookSnapshot,
    FearGreed,
    FundingRate,
    MarketMetrics,
    SeriesName,
)
from tests.unit.builders import levels

DAY = datetime(2026, 12, 1, tzinfo=UTC)


def candle(minute: int, price: int = 100) -> Candle:
    return Candle(
        DAY + minute * MINUTE, D(price), D(price + 5), D(price - 5), D(price + 1),
        D(2), D(200), 3, D(1), D(100),
    )  # fmt: skip


async def test_saving_twice_adds_nothing(storage: SqlStorage) -> None:
    async with storage.begin() as tx:
        assert await tx.market.add_candles(1, [candle(0), candle(1)]) == 2
        assert await tx.market.add_candles(1, [candle(0, 999), candle(1), candle(2)]) == 1
        assert await tx.market.add_mark_candles(1, [candle(0)]) == 1
        assert await tx.market.add_mark_candles(1, [candle(0)]) == 0
        found = await tx.market.candles(1, Interval.M1, mark=False, start=None, end=None, limit=10)
    assert found == [candle(0), candle(1), candle(2)]


async def test_empty_values_are_completed_but_never_replaced(storage: SqlStorage) -> None:
    async with storage.begin() as tx:
        await tx.market.add_funding_rates(1, [FundingRate(DAY, D("0.0001"), None)])
        assert await tx.market.add_funding_rates(1, [FundingRate(DAY, D("0.5"), D(100))]) == 1
        assert await tx.market.add_funding_rates(1, [FundingRate(DAY, D("0.5"), D(200))]) == 0
        (rate,) = await tx.market.funding_rates(1, start=None, end=None, limit=5)
        assert rate == FundingRate(DAY, D("0.0001"), D(100))

        await tx.market.add_metrics(1, [MarketMetrics(DAY, open_interest=D(5))])
        full = MarketMetrics(DAY, D(9), D(1), D(2), D(3), D(4), D(5))
        assert await tx.market.missing(SeriesName.METRICS, 1, DAY, DAY) == [(DAY, DAY)]
        assert await tx.market.add_metrics(1, [full]) == 1
        assert await tx.market.missing(SeriesName.METRICS, 1, DAY, DAY) == []
        (metrics,) = await tx.market.metrics(1, start=DAY, end=None, limit=5)
        assert metrics == MarketMetrics(DAY, D(5), D(1), D(2), D(3), D(4), D(5))


async def test_missing_ranges(storage: SqlStorage) -> None:
    def at(minute: int) -> datetime:
        return DAY + minute * MINUTE

    async with storage.begin() as tx:
        everything = await tx.market.missing(SeriesName.CANDLES, 1, at(0), at(9))
        assert everything == [(at(0), at(9))]
        await tx.market.add_candles(1, [candle(n) for n in (2, 3, 6, 7)])
        gaps = await tx.market.missing(SeriesName.CANDLES, 1, at(0), at(9))
        assert gaps == [(at(0), at(1)), (at(4), at(5)), (at(8), at(9))]
        assert await tx.market.missing(SeriesName.CANDLES, 1, at(2), at(3)) == []
        assert await tx.market.missing(SeriesName.CANDLES, 1, at(3), at(2)) == []
        assert await tx.market.bounds(SeriesName.CANDLES, 1) == (at(2), at(7))
        assert await tx.market.count(SeriesName.CANDLES, 1, at(3), at(7)) == 2


async def test_longer_candles(storage: SqlStorage) -> None:
    async with storage.begin() as tx:
        await tx.market.add_candles(1, [candle(n, 100 + n) for n in range(14)])
        found = await tx.market.candles(1, Interval.M5, mark=False, start=None, end=None, limit=10)
        # Minutes 10-13 are saved, but the interval 10-14 is not finished yet.
        assert [c.open_time for c in found] == [DAY, DAY + 5 * MINUTE]
        assert found[1] == Candle(
            DAY + 5 * MINUTE, D(105), D(114), D(100), D(110), D(10), D(1000), 15, D(5), D(500)
        )
        await tx.market.add_candles(1, [candle(14)])
        latest = await tx.market.candles(1, Interval.M5, mark=False, start=None, end=None, limit=2)
        assert [c.open_time for c in latest] == [DAY + 5 * MINUTE, DAY + 10 * MINUTE]
        first = await tx.market.candles(
            1, Interval.M5, mark=False, start=DAY - timedelta(days=9), end=None, limit=1
        )
        assert [c.open_time for c in first] == [DAY]
        middle = await tx.market.candles(
            1, Interval.M5, mark=False, start=DAY + MINUTE, end=DAY + 5 * MINUTE, limit=9
        )
        assert [c.open_time for c in middle] == [DAY + 5 * MINUTE]


async def test_books_fear_greed_and_checkpoints(storage: SqlStorage) -> None:
    snapshot = BookSnapshot(DAY, OrderBook(levels(("100.10", "1.500")), levels(("100.20", "2"))))
    async with storage.begin() as tx:
        assert await tx.market.add_book_snapshot(1, snapshot) == 1
        assert await tx.market.add_book_snapshot(1, snapshot) == 0
        assert await tx.market.book_snapshots(1, start=None, end=None, limit=5) == [snapshot]
        values = [FearGreed(date(2026, 12, day), day, "Fear") for day in (1, 2, 3)]
        assert await tx.market.add_fear_greed(values) == 3
        assert await tx.market.fear_greed(start=None, end=None, limit=2) == values[1:]

        assert await tx.market.checkpoint(1, "trading") is None
        await tx.market.save_checkpoint(1, "trading", DAY)
        await tx.market.save_checkpoint(1, "trading", DAY - MINUTE)
        assert await tx.market.checkpoint(1, "trading") == DAY
        latest = await tx.market.latest_times(1)
        assert latest["order_book_snapshots"] == DAY
        assert latest["candles_1m"] is None
        assert await tx.market.database_size() > 0


async def test_an_error_undoes_the_whole_transaction(
    storage: SqlStorage, owner: asyncpg.Connection
) -> None:
    try:
        async with storage.begin() as tx:
            await tx.market.add_candles(1, [candle(0)])
            raise RuntimeError
    except RuntimeError:
        pass
    assert await owner.fetchval("SELECT count(*) FROM candles_1m") == 0
