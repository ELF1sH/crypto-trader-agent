from decimal import Decimal as D

import pytest

from exchange.domain.types import (
    LedgerEntryType,
    Liquidity,
    OrderStatus,
    OrderType,
    PositionStatus,
    RejectReason,
)
from tests.unit.builders import BTC, NOW, levels, make_account, market, only_position, submit


def test_worked_example() -> None:
    """docs/trading-rules.md, section 13."""
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    assert trading.account.balance == D(9995)
    assert trading.free_balance == D(9495)
    assert position.liquidation_price == D("95381.60")

    submit(trading, "market", "0.1", "98000")
    assert trading.account.balance == D("9990.10")
    assert trading.free_balance == D("9000.10")
    assert position.entry_price == D(99000)
    assert position.margin == D(990)
    assert position.liquidation_price == D("94427.80")

    trading.charge_funding(position, position.quantity, D("0.0001"), D(99500), NOW, BTC, NOW)
    assert trading.account.balance == D("9988.11")
    assert trading.free_balance == D("8998.11")

    submit(trading, "market", "0.2", "101000", action="close")
    assert trading.account.balance == D("10378.01")
    assert trading.free_balance == D("10378.01")
    assert position.status is PositionStatus.CLOSED
    assert position.realized_pnl == D(400)


def test_liquidation_loses_the_margin_and_nothing_else() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    submit(trading, "market", "0.1", "98000")
    position = only_position(trading)
    trading.charge_funding(position, position.quantity, D("0.0001"), D(99500), NOW, BTC, NOW)

    trading.on_market(BTC, market("94500", mark="94427.80"), NOW)

    assert position.status is PositionStatus.LIQUIDATED
    assert trading.account.balance == D("8998.11")
    trade = trading.changes.trades[-1]
    assert (trade.price, trade.fee, trade.realized_pnl) == (D(94050), D(0), D(-990))
    order = trading.changes.orders[trade.order_id]
    assert (order.type, order.status) == (OrderType.LIQUIDATION, OrderStatus.FILLED)


def test_orders_with_different_leverage_share_one_margin() -> None:
    """docs/trading-rules.md, section 13, last point."""
    trading = make_account()
    submit(trading, "market", "0.1", "100000", leverage=5)
    position = only_position(trading)
    assert (position.leverage, position.margin) == (D(5), D(2000))

    submit(trading, "market", "0.1", "98000", leverage=20)
    assert only_position(trading) is position
    assert (position.entry_price, position.margin) == (D(99000), D(2490))
    assert position.leverage == D("7.95180723")
    assert position.liquidation_price == D("86897.60")
    assert trading.free_balance == D(10000) - D("9.90") - D(2490)


def test_closing_and_funding_do_not_change_the_leverage() -> None:
    trading = make_account(balance="2510")
    submit(trading, "market", "0.1", "100000", leverage=5)
    submit(trading, "market", "0.1", "100000", leverage=20)
    position = only_position(trading)
    assert trading.free_balance == D(0)
    trading.charge_funding(position, position.quantity, D("0.001"), D(100000), NOW, BTC, NOW)
    assert (position.margin, position.leverage) == (D(2480), D(8))
    submit(trading, "market", "0.05", "100000", action="close")
    assert (position.margin, position.leverage) == (D(1860), D(8))
    submit(trading, "market", "0.15", "100000", action="close")
    assert (position.status, position.leverage) == (PositionStatus.CLOSED, D(8))


def test_long_and_short_keep_their_own_leverage() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000", side="long", leverage=5)
    submit(trading, "market", "0.1", "100000", side="short", leverage=20)
    assert {(p.side.value, p.leverage, p.margin) for p in trading.positions} == {
        ("long", D(5), D(2000)),
        ("short", D(20), D(500)),
    }


def test_a_new_position_starts_with_the_leverage_of_its_own_order() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000", leverage=20)
    submit(trading, "market", "0.1", "100000", action="close")
    submit(trading, "market", "0.1", "100000", leverage=3)
    assert (only_position(trading).leverage, only_position(trading).margin) == (
        D(3),
        D("3333.33333333"),
    )


def test_waiting_limit_orders_keep_their_own_leverage() -> None:
    trading = make_account()
    low = submit(trading, "limit", "0.1", "100000", limit="90000", leverage=5)
    high = submit(trading, "limit", "0.1", "100000", limit="80000", leverage=20)
    assert (low.reserved_margin, high.reserved_margin) == (D("1801.8"), D("401.6"))
    trading.on_market(BTC, market("90000"), NOW)
    assert (only_position(trading).leverage, only_position(trading).margin) == (D(5), D(1800))
    trading.on_market(BTC, market("80000", mark="85000"), NOW)
    assert only_position(trading).margin == D(2200)
    assert only_position(trading).leverage == D("7.72727273")


def test_mark_price_just_before_liquidation_changes_nothing() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    trading.on_market(BTC, market("90000", mark="95381.70"), NOW)
    assert only_position(trading).status is PositionStatus.OPEN


def test_market_order_walks_through_the_book() -> None:
    trading = make_account()
    book = market("100", asks=levels(("100", "1"), ("101", "2"), ("102", "5")))
    order = submit(trading, "market", "4", book)
    assert order.status is OrderStatus.FILLED
    assert [(t.price, t.quantity) for t in trading.changes.trades] == [
        (D(100), D(1)),
        (D(101), D(2)),
        (D(102), D(1)),
    ]
    assert all(t.liquidity is Liquidity.TAKER for t in trading.changes.trades)


def test_rest_of_a_market_order_is_cancelled_when_the_book_ends() -> None:
    trading = make_account()
    order = submit(trading, "market", "4", market("100", asks=levels(("100", "1"))))
    assert order.status is OrderStatus.CANCELLED
    assert order.filled_quantity == D(1)
    assert only_position(trading).quantity == D(1)


def test_market_order_is_all_or_nothing_on_balance() -> None:
    trading = make_account(balance="502")
    order = submit(trading, "market", "0.1", "100000")
    assert (order.status, order.reject_reason) == (
        OrderStatus.REJECTED,
        RejectReason.INSUFFICIENT_BALANCE,
    )
    assert trading.positions == []
    assert trading.changes.trades == []

    exact = make_account(balance="505")
    assert submit(exact, "market", "0.1", "100000").status is OrderStatus.FILLED
    assert exact.free_balance == D(0)


def test_limit_order_waits_reserves_and_fills_as_maker() -> None:
    trading = make_account()
    order = submit(trading, "limit", "0.1", "100000", limit="99000")
    assert order.status is OrderStatus.OPEN
    assert order.reserved_margin == D("496.98")
    assert trading.free_balance == D("9503.02")

    trading.on_market(BTC, market("99000", asks=levels(("99000", "0.04"))), NOW)
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert trading.free_balance == D("9503.02")

    trading.on_market(BTC, market("98000"), NOW)
    assert order.status is OrderStatus.FILLED
    assert order.reserved_margin == D(0)
    assert only_position(trading).entry_price == D(99000)
    assert only_position(trading).margin == D(495)
    assert {t.liquidity for t in trading.changes.trades} == {Liquidity.MAKER}
    assert trading.account.balance == D("9998.02")


def test_a_waiting_closing_limit_pays_the_maker_fee() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    order = submit(trading, "limit", "0.1", "100000", action="close", limit="101000")
    assert (order.status, order.reserved_margin) == (OrderStatus.OPEN, D(0))
    trading.on_market(BTC, market("101000", bids=levels(("101000", "0.04"))), NOW)
    assert order.status is OrderStatus.PARTIALLY_FILLED
    trading.on_market(BTC, market("101500"), NOW)
    assert order.status is OrderStatus.FILLED
    assert [t.liquidity for t in trading.changes.trades[1:]] == [Liquidity.MAKER] * 2
    # 9995 after opening, +100 profit, -2.02 maker fee.
    assert trading.account.balance == trading.free_balance == D("10092.98")


def test_limit_order_fills_now_up_to_its_price_and_waits_with_the_rest() -> None:
    trading = make_account()
    book = market("100", asks=levels(("100", "1"), ("101", "1"), ("103", "9")))
    order = submit(trading, "limit", "3", book, limit="101")
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert order.filled_quantity == D(2)
    assert order.reserved_margin == D("5.0702")
    assert {t.liquidity for t in trading.changes.trades} == {Liquidity.TAKER}


def test_limit_order_needs_balance_for_the_waiting_part_too() -> None:
    order = submit(make_account(balance="501"), "limit", "0.1", "100500", limit="100000")
    assert order.reject_reason is RejectReason.INSUFFICIENT_BALANCE


def test_long_and_short_are_held_at_the_same_time() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000", side="long")
    submit(trading, "market", "0.1", "100000", side="short")
    assert len(trading.positions) == 2
    assert trading.free_balance == D(8990)


def test_closing_needs_a_position_on_that_side() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000", side="long")
    order = submit(trading, "market", "0.1", "100000", side="short", action="close")
    assert order.reject_reason is RejectReason.NO_OPEN_POSITION


def test_closing_more_than_is_open_never_reverses() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    order = submit(trading, "market", "0.5", "100000", action="close")
    assert (order.status, order.filled_quantity) == (OrderStatus.CANCELLED, D("0.1"))
    assert trading.positions == []


def test_partial_close_keeps_the_entry_price() -> None:
    trading = make_account()
    submit(trading, "market", "0.2", "100000")
    position = only_position(trading)
    submit(trading, "market", "0.05", "102000", action="close")
    assert position.entry_price == D(100000)
    assert position.quantity == D("0.15")
    assert position.margin == D(750)
    assert position.realized_pnl == D(100)


@pytest.mark.parametrize(
    ("side", "kind", "trigger", "reached", "not_reached"),
    [
        ("long", "stop_loss", "98000", "98000", "98000.1"),
        ("long", "take_profit", "102000", "102000", "101999.9"),
        ("short", "stop_loss", "102000", "102000", "101999.9"),
        ("short", "take_profit", "98000", "98000", "98000.1"),
    ],
)
def test_triggers(side: str, kind: str, trigger: str, reached: str, not_reached: str) -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000", side=side)
    order = submit(trading, kind, "0.1", "100000", side=side, action="close", trigger=trigger)
    trading.on_market(BTC, market(not_reached), NOW)
    assert order.status is OrderStatus.OPEN
    trading.on_market(BTC, market(reached), NOW)
    assert order.status is OrderStatus.FILLED
    assert trading.positions == []


def test_a_price_passed_between_two_checks_still_triggers() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    order = submit(trading, "stop_loss", "0.1", "100000", action="close", trigger="99000")
    trading.on_market(BTC, market("99500", low="98900"), NOW)
    assert order.status is OrderStatus.FILLED


def test_trigger_that_would_fire_at_once_is_rejected() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    order = submit(trading, "stop_loss", "0.1", "100000", action="close", trigger="100000")
    assert order.reject_reason is RejectReason.TRIGGER_ALREADY_REACHED


def test_a_started_stop_loss_continues_without_its_trigger() -> None:
    trading = make_account()
    submit(trading, "market", "2", "1000")
    order = submit(trading, "stop_loss", "2", "1000", action="close", trigger="990")
    trading.on_market(BTC, market("990", bids=levels(("990", "0.5"))), NOW)
    assert order.status is OrderStatus.PARTIALLY_FILLED
    trading.on_market(BTC, market("995"), NOW)
    assert order.status is OrderStatus.FILLED


def test_closing_a_position_cancels_its_waiting_closing_orders_only() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    submit(trading, "market", "0.1", "100000", side="short")
    stop = submit(trading, "stop_loss", "0.1", "100000", action="close", trigger="99000")
    exit_order = submit(trading, "limit", "0.1", "100000", action="close", limit="105000")
    entry = submit(trading, "limit", "0.1", "100000", limit="90000")
    other = submit(
        trading, "take_profit", "0.1", "100000", side="short", action="close", trigger="90000"
    )
    submit(trading, "market", "0.1", "100000", action="close")
    assert stop.status is exit_order.status is OrderStatus.CANCELLED
    assert entry.status is other.status is OrderStatus.OPEN


def test_stop_loss_comes_before_liquidation_and_take_profit() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    stop = submit(trading, "stop_loss", "0.1", "100000", action="close", trigger="99000")
    target = submit(trading, "take_profit", "0.1", "100000", action="close", trigger="101000")
    trading.on_market(BTC, market("96000", mark="95000", high="101500", low="96000"), NOW)
    assert stop.status is OrderStatus.FILLED
    assert target.status is OrderStatus.CANCELLED
    assert position.status is PositionStatus.CLOSED


def test_a_loss_larger_than_the_margin_becomes_a_liquidation() -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    order = submit(trading, "market", "0.1", "94000", action="close")
    assert position.status is PositionStatus.LIQUIDATED
    assert order.status is OrderStatus.CANCELLED
    assert trading.account.balance == D(9495)


def test_funding_takes_free_balance_first_and_then_margin() -> None:
    trading = make_account(balance="507")
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    before = position.liquidation_price
    trading.charge_funding(position, position.quantity, D("0.001"), D(100000), NOW, BTC, NOW)
    assert trading.free_balance == D(0)
    assert position.margin == D(492)
    assert position.liquidation_price > before


def test_funding_never_takes_more_than_the_account_can_pay() -> None:
    trading = make_account(balance="507")
    submit(trading, "market", "0.1", "100000")
    position = only_position(trading)
    trading.charge_funding(position, position.quantity, D("0.5"), D(100000), NOW, BTC, NOW)
    assert trading.account.balance == D(0)
    assert position.margin == D(0)


def test_a_reject_leaves_no_trace_in_the_ledger() -> None:
    trading = make_account(balance="1")
    submit(trading, "market", "0.1", "100000")
    assert trading.changes.ledger == []
    assert [e for e in trading.changes.ledger if e.type is LedgerEntryType.FEE] == []


@pytest.mark.parametrize(("action", "side"), [("open", "long"), ("close", "long")])
def test_an_empty_book_rejects_a_market_order(action: str, side: str) -> None:
    trading = make_account()
    submit(trading, "market", "0.1", "100000")
    order = submit(trading, "market", "0.1", market("100000", bids=(), asks=()), action=action)
    assert order.reject_reason is RejectReason.PRICES_STALE
