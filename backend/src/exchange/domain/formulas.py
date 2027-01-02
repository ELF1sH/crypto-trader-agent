"""Every amount in docs/trading-rules.md. Names follow section 1 of that file."""

from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal

from exchange.domain.types import PositionSide

ZERO = Decimal(0)
AMOUNT_STEP = Decimal("0.00000001")


def to_amount(value: Decimal) -> Decimal:
    """Round to the 8 decimal places that are saved."""
    return value.quantize(AMOUNT_STEP, rounding=ROUND_HALF_EVEN)


def initial_margin(price: Decimal, quantity: Decimal, leverage: int) -> Decimal:
    return to_amount(price * quantity / leverage)


def trade_fee(price: Decimal, quantity: Decimal, fee_rate: Decimal) -> Decimal:
    return to_amount(price * quantity * fee_rate)


def average_entry_price(
    entry_price: Decimal, quantity: Decimal, fill_price: Decimal, fill_quantity: Decimal
) -> Decimal:
    total = entry_price * quantity + fill_price * fill_quantity
    return to_amount(total / (quantity + fill_quantity))


def average_leverage(
    leverage: Decimal, value: Decimal, fill_leverage: int, fill_value: Decimal
) -> Decimal:
    """Leverage of a position after a fill. Each value counts with the margin it needed."""
    return to_amount((value + fill_value) / (value / leverage + fill_value / fill_leverage))


def profit(side: PositionSide, entry_price: Decimal, price: Decimal, quantity: Decimal) -> Decimal:
    difference = price - entry_price if side is PositionSide.LONG else entry_price - price
    return to_amount(difference * quantity)


def freed_margin(margin: Decimal, quantity: Decimal, closed_quantity: Decimal) -> Decimal:
    if closed_quantity == quantity:
        return margin
    return to_amount(margin * closed_quantity / quantity)


def limit_order_reserve(
    limit_price: Decimal, waiting_quantity: Decimal, leverage: int, maker_fee_rate: Decimal
) -> Decimal:
    value = limit_price * waiting_quantity
    return to_amount(value / leverage + value * maker_fee_rate)


def liquidation_price(
    side: PositionSide,
    entry_price: Decimal,
    quantity: Decimal,
    margin: Decimal,
    maintenance_margin_rate: Decimal,
    price_step: Decimal,
) -> Decimal:
    """Mark price at which the position is liquidated. Zero means never."""
    value = entry_price * quantity
    if side is PositionSide.LONG:
        price = (value - margin) / (quantity * (1 - maintenance_margin_rate))
        rounding = ROUND_CEILING
    else:
        price = (value + margin) / (quantity * (1 + maintenance_margin_rate))
        rounding = ROUND_FLOOR
    if price <= ZERO:
        return ZERO
    return (price / price_step).quantize(Decimal(1), rounding=rounding) * price_step


def bankruptcy_price(
    side: PositionSide, entry_price: Decimal, quantity: Decimal, margin: Decimal
) -> Decimal:
    """Price at which the loss equals the whole margin. A liquidation trade uses it."""
    distance = margin / quantity
    price = entry_price - distance if side is PositionSide.LONG else entry_price + distance
    return max(to_amount(price), AMOUNT_STEP)


def funding_amount(
    side: PositionSide, mark_price: Decimal, quantity: Decimal, rate: Decimal
) -> Decimal:
    """Effect on the balance: negative when the position pays."""
    payment = to_amount(mark_price * quantity * rate)
    return -payment if side is PositionSide.LONG else payment
