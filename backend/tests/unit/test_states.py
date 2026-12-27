import itertools
from decimal import Decimal as D

import pytest

from exchange.domain.entities import Order, Position
from exchange.domain.errors import InvalidStateChangeError
from exchange.domain.types import OrderStatus, PositionSide, PositionStatus
from tests.unit.builders import NOW, make_account, make_order, new_id

S = OrderStatus
ALLOWED = {
    (S.PENDING, S.REJECTED),
    (S.PENDING, S.OPEN),
    (S.PENDING, S.CANCELLED),
    (S.OPEN, S.PARTIALLY_FILLED),
    (S.OPEN, S.FILLED),
    (S.OPEN, S.CANCELLED),
    (S.PARTIALLY_FILLED, S.FILLED),
    (S.PARTIALLY_FILLED, S.CANCELLED),
}


def order_in(status: OrderStatus) -> Order:
    order = make_order(make_account(), "market", "0.1")
    order.status = status
    return order


@pytest.mark.parametrize(("before", "after"), sorted(ALLOWED))
def test_allowed_order_changes(before: OrderStatus, after: OrderStatus) -> None:
    order = order_in(before)
    order.change_status(after, NOW)
    assert order.status is after


@pytest.mark.parametrize(("before", "after"), sorted(set(itertools.product(S, S)) - ALLOWED))
def test_every_other_order_change_is_refused(before: OrderStatus, after: OrderStatus) -> None:
    order = order_in(before)
    with pytest.raises(InvalidStateChangeError):
        order.change_status(after, NOW)
    assert order.status is before


@pytest.mark.parametrize("quantity", ["0", "-0.1", "0.2"])
def test_a_fill_must_fit_the_order(quantity: str) -> None:
    with pytest.raises(InvalidStateChangeError):
        order_in(S.OPEN).add_fill(D(quantity), NOW)


def make_position(status: PositionStatus) -> Position:
    return Position(
        id=new_id(),
        account_id=new_id(),
        instrument_id=1,
        side=PositionSide.LONG,
        leverage=20,
        opened_at=NOW,
        changed_at=NOW,
        status=status,
    )


@pytest.mark.parametrize(
    ("before", "after"), list(itertools.product(PositionStatus, PositionStatus))
)
def test_position_changes(before: PositionStatus, after: PositionStatus) -> None:
    position = make_position(before)
    if before is PositionStatus.OPEN and after is not PositionStatus.OPEN:
        position.finish(after, NOW)
        assert position.status is after
        assert position.closed_at == NOW
    else:
        with pytest.raises(InvalidStateChangeError):
            position.finish(after, NOW)
