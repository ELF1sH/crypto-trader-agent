"""Scheduled work next to the trading loop."""

import asyncio
import time
from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest

from exchange.domain.candles import MINUTE, floor_time
from exchange.engine.jobs import Jobs
from exchange.services.errors import SourceError
from exchange.services.ports import FundingRate, MarkPriceUpdate, SeriesName
from exchange.services.queries import EquityService
from tests.integration.engine_kit import EngineKit
from tests.unit.builders import NOW


@pytest.fixture
def jobs(kit: EngineKit) -> Jobs:
    equity = EquityService(kit.storage, kit.clock)
    return Jobs(kit.market, kit.status, kit.loop, kit.market_data, equity, kit.clock)


async def test_only_fresh_prices_are_saved(kit: EngineKit, jobs: Jobs) -> None:
    await kit.account()

    async def rows() -> tuple[int, int]:
        books = await kit.owner.fetch("SELECT time FROM order_book_snapshots")
        equity = await kit.owner.fetch("SELECT time FROM equity_snapshots")
        return len(books), len(equity)

    async def save() -> None:
        await jobs.save_book()
        await jobs.save_equity()

    await save()
    assert await rows() == (0, 0), "no prices yet"
    kit.price("100000")
    await save()
    await save()
    assert await rows() == (1, 1), "the same moment is saved once"
    kit.clock.advance(minutes=6)
    await save()
    assert await rows() == (1, 1), "the prices are old"


async def test_a_funding_rate_is_asked_for_until_it_is_published(
    kit: EngineKit, jobs: Jobs
) -> None:
    kit.price("100000")
    await jobs.fetch_funding()
    assert kit.source.requests == [], "no funding time has passed"

    kit.clock.advance(hours=4)
    funding_time = NOW + timedelta(hours=4)
    kit.market.apply(MarkPriceUpdate(D(100000), kit.clock.now(), funding_time + timedelta(hours=8)))
    await jobs.fetch_funding()
    await jobs.fetch_funding()
    assert len(kit.source.requests) == 2
    kit.source.rates = [FundingRate(funding_time + timedelta(milliseconds=2), D("0.0001"), None)]
    for _ in range(3):
        await jobs.fetch_funding()
    assert len(kit.source.requests) == 3, "the rate is known now"


async def test_a_failed_job_does_not_stop_the_engine(jobs: Jobs) -> None:
    for error in (SourceError("Binance is down"), RuntimeError("a bug")):

        async def fail(error: Exception = error) -> None:
            raise error

        await jobs._attempt(fail)


async def test_metrics_are_only_asked_for_on_whole_steps(kit: EngineKit) -> None:
    end = NOW + 3 * MINUTE
    assert await kit.market_data.fill(SeriesName.METRICS, NOW - timedelta(hours=1), end) == 13
    assert kit.source.requests == [("metrics", NOW - timedelta(hours=1), NOW)]
    assert await kit.market_data.fill(SeriesName.METRICS, NOW - timedelta(hours=1), end) == 0
    assert len(kit.source.requests) == 1


async def test_a_job_never_runs_before_its_time(kit: EngineKit) -> None:
    """The timer and the clock are two different things, and never agree exactly."""

    class SlowClock:
        def now(self) -> datetime:
            return NOW + timedelta(seconds=time.monotonic() - started) * 0.9

    started, clock, step = time.monotonic(), SlowClock(), timedelta(milliseconds=100)
    equity = EquityService(kit.storage, clock)
    jobs = Jobs(kit.market, kit.status, kit.loop, kit.market_data, equity, clock)
    steps: list[datetime] = []

    async def job() -> None:
        steps.append(floor_time(clock.now(), step))

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(1):
            await jobs._repeat(step, timedelta(0), job)
    assert len(steps) >= 5
    assert len(set(steps)) == len(steps), "a step was counted twice, so another one is lost"
    assert steps[0] == NOW + step
