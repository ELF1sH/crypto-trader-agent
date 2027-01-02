"""Live trading: the whole path from a saved order to money, against a real database."""

import asyncio
from datetime import timedelta
from decimal import Decimal as D
from uuid import UUID

import asyncpg
import pytest
from sqlalchemy import URL

from exchange.domain.candles import MINUTE
from exchange.services.errors import OrderAlreadyFinalError
from exchange.services.events import EngineStatus
from exchange.services.ports import FundingRate
from tests.conftest import plain
from tests.integration.engine_kit import EngineKit
from tests.unit.builders import NOW


async def test_market_order_opens_and_closes_a_position(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        opened = await kit.order(account, "market")
        assert await kit.order_status(opened) == "filled"
        assert await kit.balance(account) == D(9995)
        await kit.pass_time(1, "101000")
        await kit.order(account, "market", action="close")
    assert await kit.balance(account) == D("10089.95")


async def test_an_order_is_found_without_its_notification(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running():
        order = await kit.order(account, "market", announce=False)
        await kit.pass_time(4, "100000")
        assert await kit.order_status(order) == "filled"


async def test_limit_order_waits_for_its_price(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        order = await kit.order(account, "limit", limit="99000")
        assert await kit.order_status(order) == "open"
        await kit.pass_time(1, "99000.1")
        assert await kit.order_status(order) == "open"
        await kit.pass_time(1, "98500")
        assert await kit.order_status(order) == "filled"
    (trade,) = await kit.trades()
    assert (trade["price"], trade["liquidity"], trade["is_recovered"]) == (D(99000), "maker", False)


async def test_stop_loss_fires_even_if_the_price_came_back_at_once(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market")
        stop = await kit.order(account, "stop_loss", action="close", trigger="99000")
        kit.price("98900")
        kit.price("99500")
        await kit.settle()
        assert await kit.order_status(stop) == "filled"
    assert (await kit.trades())[-1]["price"] == D(99500)


async def test_a_new_order_never_reacts_to_an_older_price(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market")
        kit.price("98000")
        kit.price("100000")
        stop = await kit.order(account, "stop_loss", action="close", trigger="99000")
        await kit.pass_time(1, "100000")
        assert await kit.order_status(stop) == "open"


async def test_liquidation_follows_the_mark_price(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market")
        stop = await kit.order(account, "stop_loss", action="close", trigger="90000")
        kit.price("96000", mark="95381.60")
        await kit.settle()
    assert await kit.balance(account) == D(9495)
    assert await kit.order_status(stop) == "cancelled"
    assert await kit.owner.fetchval("SELECT status FROM positions") == "liquidated"


async def test_accounts_do_not_affect_each_other(kit: EngineKit) -> None:
    first, second = await kit.account(), await kit.account()
    async with kit.running("100000"):
        await kit.order(first, "market")
        await kit.order(second, "market", leverage=10)
        kit.price("95000", mark="95000")
        await kit.settle()
    states = await kit.owner.fetch("SELECT account_id, status FROM positions")
    assert {row["account_id"]: row["status"] for row in states} == {
        first: "liquidated",
        second: "open",
    }


async def test_leverage_is_saved_with_the_order_and_the_position(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market", leverage=5)
        waiting = await kit.order(account, "limit", limit="90000", leverage=20)
    # A new engine has only what was saved, and still fills the order with its own leverage.
    async with kit.restarted().running("90000"):
        await kit.settle()
    row = await kit.owner.fetchrow("SELECT leverage, margin FROM positions")
    assert row is not None
    assert (row["leverage"], row["margin"]) == (D("7.75510204"), D(2450))
    saved = await kit.owner.fetchval("SELECT leverage FROM orders WHERE id = $1", waiting)
    assert saved == 20


async def accepted_limit(kit: EngineKit) -> tuple[UUID, UUID]:
    account = await kit.account()
    order = await kit.order(account, "limit", limit="99000", announce=False)
    kit.price("100000")
    snapshot = kit.market.peek()
    assert snapshot is not None
    await kit.trading.process_pending(snapshot)
    assert await kit.order_status(order) == "open"
    return account, order


async def try_to_cancel(kit: EngineKit, account: UUID, order: UUID) -> bool:
    try:
        await kit.orders.cancel(account, order)
    except OrderAlreadyFinalError:
        return False
    return True


async def fill(kit: EngineKit) -> None:
    kit.price("98000")
    snapshot = kit.market.peek()
    assert snapshot is not None
    await kit.trading.apply_market(snapshot)


@pytest.mark.parametrize("winner", ["cancelled", "filled"])
async def test_whoever_locks_the_account_first_wins(
    kit: EngineKit, owner_url: URL, winner: str
) -> None:
    """Both wait for the same lock, in a known order. The second one finds the work done."""
    async with kit.running("100000"):
        pass
    account, order = await accepted_limit(kit)
    holder = await asyncpg.connect(plain(owner_url))

    async def until_waiting(count: int) -> None:
        async with asyncio.timeout(5):
            while count != await kit.owner.fetchval(  # noqa: ASYNC110 - nothing to wait on
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            ):
                await asyncio.sleep(0.01)

    try:
        async with holder.transaction():
            await holder.execute("SELECT 1 FROM accounts WHERE id = $1 FOR UPDATE", account)
            if winner == "cancelled":
                cancelling = asyncio.create_task(try_to_cancel(kit, account, order))
                await until_waiting(1)
                filling = asyncio.create_task(fill(kit))
            else:
                filling = asyncio.create_task(fill(kit))
                await until_waiting(1)
                cancelling = asyncio.create_task(try_to_cancel(kit, account, order))
            await until_waiting(2)
        await filling
        assert await cancelling is (winner == "cancelled")
    finally:
        await holder.close()
    assert await kit.order_status(order) == winner


async def test_cancelling_and_filling_many_orders_at_once(kit: EngineKit) -> None:
    """In any order of events, an order ends in exactly one state."""
    async with kit.running("100000"):
        pass
    placed = [await accepted_limit(kit) for _ in range(40)]
    cancelled = await asyncio.gather(
        *(try_to_cancel(kit, *ids) for ids in reversed(placed)), fill(kit)
    )
    statuses = [await kit.order_status(order) for _, order in reversed(placed)]
    assert statuses == ["cancelled" if done else "filled" for done in cancelled[:-1]]


async def test_orders_are_rejected_when_prices_go_stale(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.pass_time(11, None)
        await kit.until(EngineStatus.STALE)
        order = await kit.order(account, "market")
        await asyncio.sleep(0.05)
        kit.loop._market.changed.set()
        await asyncio.sleep(0.1)
        assert await kit.order_status(order) == "prices_stale"
        kit.price("100000")
        await kit.until(EngineStatus.LIVE)


async def test_funding_is_charged_once_for_the_quantity_held_at_that_moment(
    kit: EngineKit,
) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market", "0.2")
        await kit.pass_time(20, "100000")
        funding_time = kit.clock.now() - timedelta(seconds=5)
        # Half of it was closed after the funding time, before the rate was published.
        await kit.order(account, "market", "0.1", action="close")
        before = await kit.balance(account)
        async with kit.storage.begin() as tx:
            rate = FundingRate(funding_time, D("0.0001"), D(99500))
            await tx.market.add_funding_rates(1, [rate])
        for _ in range(3):
            kit.loop.expect_funding()
            await kit.settle()
    assert await kit.balance(account) == before - D("1.99")
    entries = await kit.owner.fetch("SELECT * FROM ledger_entries WHERE type = 'funding'")
    assert [entry["funding_time"] for entry in entries] == [funding_time]


async def test_funding_is_charged_to_a_position_closed_since(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market", "0.2", side="short")
        await kit.pass_time(5, "100000")
        funding_time = kit.clock.now()
        await kit.pass_time(5, "100000")
        await kit.order(account, "market", "0.2", side="short", action="close")
        before = await kit.balance(account)
        async with kit.storage.begin() as tx:
            await tx.market.add_funding_rates(1, [FundingRate(funding_time, D("0.0001"), D(99500))])
        kit.loop.expect_funding()
        await kit.settle()
    assert await kit.balance(account) == before + D("1.99")


async def test_covered_minutes_are_finished_without_a_replay(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "limit", limit="99000")
        for _ in range(4):
            await kit.pass_time(60, "100000")
        # The candles show a lower price, but live prices covered these minutes completely.
        kit.source.price = D(90000)
        for _ in range(3):
            await kit.pass_time(60, "100000")
        assert await kit.checkpoint() >= NOW + 5 * MINUTE
    assert await kit.trades() == []


async def test_a_broken_account_does_not_stop_the_others(
    kit: EngineKit, monkeypatch: pytest.MonkeyPatch
) -> None:
    from exchange.domain.errors import InvariantError
    from exchange.domain.trading_account import TradingAccount

    broken, healthy = await kit.account(), await kit.account()
    check = TradingAccount._check

    def fail(self: TradingAccount) -> None:
        if self.account.id == broken:
            raise InvariantError("made to fail")
        check(self)

    monkeypatch.setattr(TradingAccount, "_check", fail)
    async with kit.running("100000"):
        first = await kit.order(broken, "market")
        second = await kit.order(healthy, "market")
        assert await kit.order_status(first) == "pending"
        assert await kit.order_status(second) == "filled"
    assert await kit.balance(broken) == D(10000)
    await kit.owner.execute("UPDATE orders SET status = 'cancelled' WHERE status = 'pending'")
