"""Market data as the trading rules see it."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from exchange.domain.formulas import ZERO
from exchange.domain.types import Liquidity, OrderAction, PositionSide


@dataclass(frozen=True, slots=True)
class Instrument:
    id: int
    symbol: str
    price_step: Decimal
    quantity_step: Decimal
    min_order_value: Decimal
    max_leverage: int
    maker_fee_rate: Decimal
    taker_fee_rate: Decimal
    maintenance_margin_rate: Decimal
    is_active: bool = True

    def fee_rate(self, liquidity: Liquidity) -> Decimal:
        return self.maker_fee_rate if liquidity is Liquidity.MAKER else self.taker_fee_rate


@dataclass(frozen=True, slots=True)
class BookLevel:
    price: Decimal
    quantity: Decimal


@dataclass(frozen=True, slots=True)
class OrderBook:
    """Best price first on both sides."""

    bids: tuple[BookLevel, ...]
    asks: tuple[BookLevel, ...]


@dataclass(frozen=True, slots=True)
class Fill:
    price: Decimal
    quantity: Decimal
    liquidity: Liquidity


@dataclass(frozen=True, slots=True)
class PriceRange:
    """Lowest and highest price seen since the previous check."""

    low: Decimal
    high: Decimal


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    """Live market at one moment, plus every price passed since the previous snapshot."""

    last_price: Decimal
    mark_price: Decimal
    book: OrderBook
    last_range: PriceRange
    mark_range: PriceRange


@dataclass(frozen=True, slots=True)
class PriceBar:
    open: Decimal
    high: Decimal
    low: Decimal


@dataclass(frozen=True, slots=True)
class MissedMinute:
    """One finished minute that has to be replayed after an outage."""

    open_time: datetime
    last: PriceBar
    mark: PriceBar


def is_buy(side: PositionSide, action: OrderAction) -> bool:
    return (side is PositionSide.LONG) == (action is OrderAction.OPEN)


def _is_within_limit(price: Decimal, limit_price: Decimal | None, *, buy: bool) -> bool:
    if limit_price is None:
        return True
    return price <= limit_price if buy else price >= limit_price


def take_from_book(
    book: OrderBook, quantity: Decimal, *, buy: bool, limit_price: Decimal | None = None
) -> list[Fill]:
    """Walk through the book level by level. May return less than the asked quantity."""
    fills: list[Fill] = []
    left = quantity
    for level in book.asks if buy else book.bids:
        if left <= ZERO or not _is_within_limit(level.price, limit_price, buy=buy):
            break
        taken = min(left, level.quantity)
        if taken > ZERO:
            fills.append(Fill(level.price, taken, Liquidity.TAKER))
            left -= taken
    return fills


def quantity_within_limit(book: OrderBook, limit_price: Decimal, *, buy: bool) -> Decimal:
    """Quantity shown on the other side of the book at the limit price or better."""
    levels = book.asks if buy else book.bids
    return sum(
        (level.quantity for level in levels if _is_within_limit(level.price, limit_price, buy=buy)),
        ZERO,
    )
