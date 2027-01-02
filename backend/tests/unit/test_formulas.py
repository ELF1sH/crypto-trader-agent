from decimal import Decimal as D

import pytest

from exchange.domain import formulas
from exchange.domain.types import PositionSide

LONG, SHORT = PositionSide.LONG, PositionSide.SHORT


def test_margin_and_fee_of_a_fill() -> None:
    assert formulas.initial_margin(D(100000), D("0.1"), 20) == D(500)
    assert formulas.trade_fee(D(100000), D("0.1"), D("0.0005")) == D(5)


def test_amounts_round_half_to_even() -> None:
    assert formulas.to_amount(D("0.000000005")) == D(0)
    assert formulas.to_amount(D("0.000000015")) == D("0.00000002")


def test_average_entry_price() -> None:
    average = formulas.average_entry_price(D(100000), D("0.1"), D(98000), D("0.1"))
    assert average == D(99000)


@pytest.mark.parametrize(
    ("before", "value", "fill", "fill_value", "expected"),
    [
        # The first fill of a position.
        ("1", "0", 7, "10000", "7"),
        ("20", "10000", 20, "9800", "20"),
        ("5", "10000", 20, "10000", "8"),
        ("20", "10000", 5, "10000", "8"),
        ("5", "10000", 20, "9800", "7.95180723"),
        ("1", "1000000", 20, "50", "1.00004750"),
    ],
)
def test_average_leverage(
    before: str, value: str, fill: int, fill_value: str, expected: str
) -> None:
    assert formulas.average_leverage(D(before), D(value), fill, D(fill_value)) == D(expected)


@pytest.mark.parametrize(
    ("side", "price", "expected"),
    [(LONG, 101000, 200), (LONG, 99000, -200), (SHORT, 101000, -200), (SHORT, 99000, 200)],
)
def test_profit(side: PositionSide, price: int, expected: int) -> None:
    assert formulas.profit(side, D(100000), D(price), D("0.2")) == D(expected)


def test_freed_margin_leaves_no_rest_when_everything_is_closed() -> None:
    assert formulas.freed_margin(D("0.00000001"), D(3), D(3)) == D("0.00000001")
    assert formulas.freed_margin(D(990), D("0.2"), D("0.05")) == D("247.5")


def test_limit_order_reserve_covers_margin_and_maker_fee() -> None:
    reserve = formulas.limit_order_reserve(D(100000), D("0.1"), 20, D("0.0002"))
    assert reserve == D(502)


@pytest.mark.parametrize(
    ("side", "entry", "quantity", "margin", "expected"),
    [
        (LONG, "100000", "0.1", "500", "95381.60"),
        (SHORT, "100000", "0.1", "500", "104581.60"),
        (LONG, "99000", "0.2", "990", "94427.80"),
        (LONG, "100000", "0.1", "10000", "0"),
    ],
)
def test_liquidation_price(
    side: PositionSide, entry: str, quantity: str, margin: str, expected: str
) -> None:
    price = formulas.liquidation_price(
        side, D(entry), D(quantity), D(margin), D("0.004"), D("0.10")
    )
    assert price == D(expected)


def test_bankruptcy_price_loses_exactly_the_margin() -> None:
    assert formulas.bankruptcy_price(LONG, D(99000), D("0.2"), D(990)) == D(94050)
    assert formulas.bankruptcy_price(SHORT, D(99000), D("0.2"), D(990)) == D(103950)


@pytest.mark.parametrize(
    ("side", "rate", "expected"),
    [
        (LONG, "0.0001", "-1.99"),
        (SHORT, "0.0001", "1.99"),
        (LONG, "-0.0001", "1.99"),
        (SHORT, "-0.0001", "-1.99"),
    ],
)
def test_funding_direction(side: PositionSide, rate: str, expected: str) -> None:
    assert formulas.funding_amount(side, D(99500), D("0.2"), D(rate)) == D(expected)
