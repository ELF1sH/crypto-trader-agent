"""Recovery rules, docs/trading-rules.md, section 9."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from exchange.domain.types import Liquidity, OrderStatus, PositionStatus
from tests.unit.builders import (
    BTC,
    NOW,
    levels,
    make_account,
    make_order,
    market,
    minute,
    only_position,
    submit,
)


@pytest.mark.parametrize(
    ("side", "trigger", "bar", "expected"),
    [
        ("long", "99000", ("99500", "99600", "98900"), "99000"),
        ("long", "99000", ("98000", "98500", "97900"), "98000"),
        ("short", "101000", ("100500", "101100", "100400"), "101000"),
        ("short", "101000", ("102000", "102500", "101900"), "102000"),
    ],
)
def test_stop_loss_uses_the_worse_of_trigger_and_open(
    side: str, trigger: str, bar: tuple[str, str, str], expected: str
) -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000", side=side)
    submit(trading, "stop_loss", "0.1", "100000", side=side, action="close", trigger=trigger)
    trading.replay_minute(BTC, minute(1, bar))
    trade = trading.changes.trades[-1]
    assert trade.price == D(expected)
    assert trade.is_recovered
    assert trade.liquidity is Liquidity.TAKER


def test_take_profit_never_gets_a_better_price_than_its_trigger() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    submit(trading, "take_profit", "0.1", "100000", action="close", trigger="101000")
    trading.replay_minute(BTC, minute(1, ("103000", "104000", "102000")))
    assert trading.changes.trades[-1].price == D(101000)


def test_limit_order_fills_completely_at_its_price_as_maker() -> None:
    trading = make_account()
    order = submit(trading, "limit", "0.1", "100000", limit="99000")
    trading.replay_minute(BTC, minute(1, ("98000", "98500", "97000")))
    trade = trading.changes.trades[-1]
    assert (order.status, trade.price) == (OrderStatus.FILLED, D(99000))
    assert trade.liquidity is Liquidity.MAKER


def test_a_recovered_limit_order_keeps_its_leverage() -> None:
    trading = make_account()
    submit(trading, "limit", "0.1", "100000", limit="99000", leverage=4)
    trading.replay_minute(BTC, minute(1, ("100000", "100000", "98000")))
    assert (only_position(trading).leverage, only_position(trading).margin) == (D(4), D(2475))


def test_the_worse_result_wins_when_a_minute_reaches_both() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    stop = submit(trading, "stop_loss", "0.1", "100000", action="close", trigger="99000")
    target = submit(trading, "take_profit", "0.1", "100000", action="close", trigger="101000")
    trading.replay_minute(BTC, minute(1, ("100000", "102000", "98000")))
    assert (stop.status, target.status) == (OrderStatus.FILLED, OrderStatus.CANCELLED)


def test_liquidation_follows_the_mark_price_candle() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    low = ("100000", "100000", "90000")
    calm = ("100000", "100000", "95381.70")
    trading.replay_minute(BTC, minute(1, last=low, mark=calm))
    assert position.status is PositionStatus.OPEN
    trading.replay_minute(BTC, minute(2, last=calm, mark=("100000", "100000", "95381.60")))
    assert position.status is PositionStatus.LIQUIDATED


def test_liquidation_comes_before_take_profit() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    submit(trading, "take_profit", "0.1", "100000", action="close", trigger="101000")
    trading.replay_minute(BTC, minute(1, ("100000", "102000", "95000")))
    assert position.status is PositionStatus.LIQUIDATED


def test_a_started_stop_loss_closes_the_rest_at_the_opening_price() -> None:
    trading = make_account()
    submit(trading, "market", "2", "1000")
    order = submit(trading, "stop_loss", "2", "1000", action="close", trigger="990")
    trading.on_market(BTC, market("990", bids=levels(("990", "0.5"))), NOW)
    trading.replay_minute(BTC, minute(1, ("1005", "1010", "1000")))
    assert order.status is OrderStatus.FILLED
    assert trading.changes.trades[-1].price == D(1005)


def test_an_order_is_checked_from_the_next_minute_on() -> None:
    trading = make_account()
    order = make_order(trading, "limit", "0.1", limit="99000", at=NOW + timedelta(seconds=5))
    trading.submit(order, BTC, market("100000"), NOW + timedelta(seconds=5))
    trading.replay_minute(BTC, minute(0, ("100000", "100000", "98000")))
    assert order.status is OrderStatus.OPEN
    trading.replay_minute(BTC, minute(1, ("100000", "100000", "98000")))
    assert order.status is OrderStatus.FILLED


def test_a_position_is_checked_from_the_minute_after_its_last_change() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    crash = ("100000", "100000", "95000")
    trading.replay_minute(BTC, minute(0, crash))
    assert position.status is PositionStatus.OPEN
    trading.replay_minute(BTC, minute(1, crash))
    assert position.status is PositionStatus.LIQUIDATED


def test_a_jump_past_the_margin_is_a_liquidation() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    submit(trading, "stop_loss", "0.1", "100000", action="close", trigger="96000")
    trading.replay_minute(BTC, minute(1, ("90000", "90500", "89000")))
    assert position.status is PositionStatus.LIQUIDATED
    assert trading.account.balance == D(9495)
