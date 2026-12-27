"""Outages: what the engine does after the PC, the engine or the internet was away."""

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal as D
from uuid import UUID

import pytest

from exchange.domain.candles import MINUTE, Candle, floor_time
from exchange.services.events import EngineStatus
from exchange.services.ports import FundingRate
from tests.integration.engine_kit import EngineKit
from tests.unit.builders import NOW


def candle(time: datetime, open_: str, high: str, low: str) -> Candle:
    one = D(1)
    return Candle(time, D(open_), D(high), D(low), D(open_), one, one, 1, one, one)


async def position_with_orders(kit: EngineKit) -> tuple[UUID, UUID, UUID, UUID]:
    account = await kit.account()
    await kit.order(account, "market")
    stop = await kit.order(account, "stop_loss", action="close", trigger="98000")
    target = await kit.order(account, "take_profit", action="close", trigger="103000")
    entry = await kit.order(account, "limit", "0.05", side="short", limit="104000")
    return account, stop, target, entry


async def test_everything_missed_is_applied_minute_by_minute(kit: EngineKit) -> None:
    async with kit.running("100000"):
        account, stop, target, entry = await position_with_orders(kit)
    pending = await kit.order(account, "market", announce=False)

    # One hour without the engine.
    kit.source.special = {
        NOW + 10 * MINUTE: candle(NOW + 10 * MINUTE, "100000", "103500", "100000"),
        NOW + 20 * MINUTE: candle(NOW + 20 * MINUTE, "103900", "104100", "103800"),
    }
    funding_time = NOW + 5 * MINUTE
    kit.clock.advance(hours=1)
    async with kit.storage.begin() as tx:
        await tx.market.add_funding_rates(1, [FundingRate(funding_time, D("0.0001"), None)])

    after = kit.restarted()
    async with after.running("104000"):
        pass

    assert await kit.order_status(pending) == "engine_offline"
    assert await kit.order_status(target) == "filled"
    assert await kit.order_status(stop) == "cancelled"
    assert await kit.order_status(entry) == "filled"
    opened, taken, short = await kit.trades()
    assert not opened["is_recovered"]
    assert (taken["price"], taken["is_recovered"]) == (D(103000), True)
    assert taken["executed_at"] == NOW + 10 * MINUTE + timedelta(seconds=59.999)
    assert (short["price"], short["liquidity"]) == (D(104000), "maker")
    # Opening fee 5, funding 1 at the candle's opening price, profit 300, fees 5.15 and 1.04.
    assert await kit.balance(account) == D(10000) - 5 - 1 + 300 - D("5.15") - D("1.04")


async def test_a_crash_during_recovery_loses_and_repeats_nothing(
    kit: EngineKit, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with kit.running("100000"):
        account, stop, *_ = await position_with_orders(kit)
    crash = NOW + 7 * MINUTE
    kit.source.special = {crash: candle(crash, "99000", "99000", "97000")}
    kit.clock.advance(minutes=15)

    after = kit.restarted()
    replay = after.trading.replay_minute
    replayed: list[datetime] = []

    async def crashing(minute: datetime) -> set[UUID]:
        if minute == crash and minute not in replayed:
            replayed.append(minute)
            # The power goes out after the work, but before the commit.
            save = type(after.storage)._begin
            assert save is not None
            raise ConnectionError("power cut")
        replayed.append(minute)
        return await replay(minute)

    monkeypatch.setattr(after.trading, "replay_minute", crashing)
    async with after.running("99000"):
        pass
    assert replayed.count(crash) == 2
    assert len(replayed) == len(set(replayed)) + 1
    assert await kit.order_status(stop) == "filled"
    assert await kit.balance(account) == D(10000) - 5 - 200 - D("4.9")


async def test_a_minute_and_its_checkpoint_are_saved_together(
    kit: EngineKit, monkeypatch: pytest.MonkeyPatch
) -> None:
    from exchange.adapters.db.market import SqlMarketRepository

    async with kit.running("100000"):
        account, stop, *_ = await position_with_orders(kit)
    minute = await kit.checkpoint() + MINUTE
    kit.clock.advance(minutes=5)
    kit.source.special = {minute: candle(minute, "99000", "99000", "97000")}
    after = kit.restarted()
    await after.market_data.prepare_minutes(minute, minute)
    # The account's orders must be older than the minute.
    await kit.owner.execute("UPDATE orders SET created_at = created_at - interval '1 hour'")

    async def fail(*_: object) -> None:
        raise ConnectionError("the database is gone")

    with monkeypatch.context() as patch:
        patch.setattr(SqlMarketRepository, "save_checkpoint", fail)
        with pytest.raises(ConnectionError):
            await after.trading.replay_minute(minute)
    assert await kit.order_status(stop) == "open"
    assert await kit.balance(account) == D(9995)

    await after.trading.replay_minute(minute)
    assert await kit.order_status(stop) == "filled"
    assert await kit.checkpoint() == minute


async def test_recovery_waits_until_binance_is_back(kit: EngineKit) -> None:
    async with kit.running("100000"):
        _, stop, *_ = await position_with_orders(kit)
    kit.source.special = {NOW + 3 * MINUTE: candle(NOW + 3 * MINUTE, "99000", "99000", "97000")}
    kit.clock.advance(minutes=10)
    after = kit.restarted()
    kit.source.down = True
    async with after.running(None):
        await asyncio.sleep(0.2)
        assert after.status.status is EngineStatus.STALE
        assert await kit.order_status(stop) == "open"
        kit.source.down = False
        after.price("99000")
        await after.until(EngineStatus.LIVE)
    assert await kit.order_status(stop) == "filled"


async def test_the_internet_was_away_while_the_engine_kept_running(kit: EngineKit) -> None:
    async with kit.running("100000"):
        _, stop, *_ = await position_with_orders(kit)
        await kit.pass_time(5, "100000")
        kit.source.down = True
        await kit.pass_time(240, None)
        await kit.until(EngineStatus.STALE)
        minute = NOW + 2 * MINUTE
        kit.source.special = {minute: candle(minute, "97500", "97500", "97000")}
        kit.source.down = False
        kit.price("100000")
        await kit.until(EngineStatus.LIVE)
    assert await kit.order_status(stop) == "filled"
    # The minute opened below the trigger, so the worse opening price counts.
    assert (await kit.trades())[-1]["price"] == D(97500)


async def test_the_minute_of_the_return_is_checked_again(kit: EngineKit) -> None:
    async with kit.running("100000"):
        _, stop, *_ = await position_with_orders(kit)
    kit.clock.advance(minutes=5)
    after = kit.restarted()
    async with after.running("100000"):
        back = floor_time(kit.clock.now(), MINUTE)
        # Just before live prices came back, the stop-loss was reached.
        kit.source.special = {back: candle(back, "100000", "100000", "97900")}
        fresh = await after.account()
        await after.order(fresh, "market")
        fresh_stop = await after.order(fresh, "stop_loss", action="close", trigger="98000")
        assert await kit.order_status(stop) == "open"
        await after.pass_time(70, "100000")
        await asyncio.sleep(0.3)
        assert await kit.order_status(stop) == "filled"
        # This one did not exist when that minute began.
        assert await kit.order_status(fresh_stop) == "open"


async def test_a_short_interruption_makes_its_minute_checked_again(kit: EngineKit) -> None:
    async with kit.running("100000"):
        _, stop, *_ = await position_with_orders(kit)
        await kit.pass_time(170, "100000")
        minute = floor_time(kit.clock.now(), MINUTE)
        kit.source.special = {minute: candle(minute, "100000", "100000", "97900")}
        await kit.pass_time(6, None)
        assert kit.status.status is EngineStatus.LIVE
        await kit.pass_time(70, "100000")
        await asyncio.sleep(0.3)
        assert await kit.order_status(stop) == "filled"


async def test_an_idle_exchange_skips_a_long_outage(kit: EngineKit) -> None:
    await kit.account()
    async with kit.running("100000"):
        pass
    kit.source.requests.clear()
    kit.clock.advance(days=30)
    async with kit.restarted().running("100000"):
        pass
    assert kit.source.requests == []
    assert await kit.checkpoint() > NOW + timedelta(days=29)
