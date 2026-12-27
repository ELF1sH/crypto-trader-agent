"""The statistics of one account, compared with a calculation on paper."""

from datetime import timedelta
from decimal import Decimal as D

from exchange.services.events import MarketTick
from exchange.services.ports import FundingRate
from exchange.services.queries import AccountQueries, EquityService
from tests.integration.engine_kit import EngineKit


async def test_statistics_match_a_calculation_by_hand(kit: EngineKit) -> None:
    account = await kit.account()
    async with kit.running("100000"):
        await kit.order(account, "market", "0.1")  # fee 5
        await kit.settle()
    held_at = kit.clock.now()
    kit.clock.advance(minutes=5)
    # 9995 - 100 = 9895, which is 1.05% below the start.
    assert await EquityService(kit.storage, kit.clock).save_snapshots(D(99000)) == 1

    kit = kit.restarted()
    async with kit.running("100000"):
        async with kit.storage.begin() as tx:  # 0.1 * 99500 * 0.0001 = 0.995
            rate = FundingRate(held_at + timedelta(seconds=1), D("0.0001"), D(99500))
            await tx.market.add_funding_rates(1, [rate])
        kit.loop.expect_funding()
        await kit.settle()
        for price, side, action in (
            ("102000", "long", "close"),  # +200, fee 5.1
            ("102000", "short", "open"),  # fee 5.1
            ("103000", "short", "close"),  # -100, fee 5.15
            ("103000", "long", "open"),  # fee 5.15, still open
        ):
            await kit.pass_time(1, price)
            await kit.order(account, "market", "0.1", side=side, action=action)
            await kit.settle()
        await kit.pass_time(1, "104000")
        snapshot = kit.market.peek()
        assert snapshot is not None
        kit.live.apply(MarketTick(1, kit.clock.now(), D(104000), D(104000), snapshot.book))
        stats = await AccountQueries(kit.storage, kit.accounts).statistics(account)

    assert stats.fees == D("25.5")
    assert stats.realized_pnl == D(100)
    assert stats.funding == D("-0.995")
    assert await kit.balance(account) == D(10000) + D(100) - D("25.5") - D("0.995")
    assert (stats.finished_positions, stats.winning_positions) == (2, 1)
    assert stats.win_rate == D("0.5")
    assert stats.largest_drop == D("0.0105")
    assert stats.equity == D("10173.505")
    assert stats.total_return == D("0.0173505")
