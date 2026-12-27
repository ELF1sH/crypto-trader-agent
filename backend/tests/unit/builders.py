"""Short ways to build trading objects in tests."""

import itertools
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any
from uuid import UUID

from exchange.domain.entities import Account, Order, Position
from exchange.domain.market import (
    BookLevel,
    Instrument,
    MarketSnapshot,
    MissedMinute,
    OrderBook,
    PriceBar,
    PriceRange,
)
from exchange.domain.trading_account import TradingAccount
from exchange.domain.types import OrderAction, OrderType, PositionSide

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
BTC = Instrument(
    id=1,
    symbol="BTCUSDT",
    price_step=D("0.10"),
    quantity_step=D("0.001"),
    min_order_value=D(50),
    max_leverage=20,
    maker_fee_rate=D("0.0002"),
    taker_fee_rate=D("0.0005"),
    maintenance_margin_rate=D("0.004"),
)


def id_factory() -> Callable[[], UUID]:
    counter = itertools.count(1)
    return lambda: UUID(int=next(counter))


new_id = id_factory()


def make_account(
    balance: str = "10000",
    positions: Iterable[Position] = (),
    orders: Iterable[Order] = (),
) -> TradingAccount:
    account = Account(
        id=new_id(),
        name="test",
        starting_balance=D(balance),
        balance=D(balance),
        created_at=NOW,
        updated_at=NOW,
    )
    return TradingAccount(account, positions, orders, new_id)


def make_order(
    trading: TradingAccount,
    kind: str,
    quantity: str,
    *,
    side: str = "long",
    action: str = "open",
    limit: str | None = None,
    trigger: str | None = None,
    leverage: int = 20,
    at: datetime = NOW,
) -> Order:
    return Order(
        id=new_id(),
        account_id=trading.account.id,
        instrument_id=BTC.id,
        position_side=PositionSide(side),
        action=OrderAction(action),
        type=OrderType(kind),
        quantity=D(quantity),
        leverage=leverage if action == "open" else None,
        limit_price=D(limit) if limit else None,
        trigger_price=D(trigger) if trigger else None,
        created_at=at,
        updated_at=at,
    )


def levels(*pairs: tuple[str, str]) -> tuple[BookLevel, ...]:
    return tuple(BookLevel(D(price), D(quantity)) for price, quantity in pairs)


def market(
    price: str,
    *,
    mark: str | None = None,
    bids: tuple[BookLevel, ...] | None = None,
    asks: tuple[BookLevel, ...] | None = None,
    low: str | None = None,
    high: str | None = None,
) -> MarketSnapshot:
    """Without explicit levels, the book offers plenty at exactly `price` on both sides."""
    last, mark_price = D(price), D(mark or price)
    deep = levels((price, "1000"))
    return MarketSnapshot(
        last_price=last,
        mark_price=mark_price,
        book=OrderBook(
            bids=deep if bids is None else bids,
            asks=deep if asks is None else asks,
        ),
        last_range=PriceRange(D(low) if low else last, D(high) if high else last),
        mark_range=PriceRange(mark_price, mark_price),
    )


def minute(
    offset: int,
    last: tuple[str, str, str],
    mark: tuple[str, str, str] | None = None,
) -> MissedMinute:
    """A minute `offset` minutes after NOW. Prices are open, high, low."""

    def bar(prices: tuple[str, str, str]) -> PriceBar:
        return PriceBar(open=D(prices[0]), high=D(prices[1]), low=D(prices[2]))

    return MissedMinute(NOW + timedelta(minutes=offset), bar(last), bar(mark or last))


def submit(
    trading: TradingAccount, kind: str, quantity: str, price: str | MarketSnapshot, **fields: Any
) -> Order:
    order = make_order(trading, kind, quantity, **fields)
    snapshot = market(price) if isinstance(price, str) else price
    trading.submit(order, BTC, snapshot, NOW)
    return order


def only_position(trading: TradingAccount) -> Position:
    (position,) = trading.positions
    return position
