"""Binance's formats, shared by REST, WebSocket and archives."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from exchange.domain.candles import MINUTE, Candle, floor_time
from exchange.services.errors import SourceError
from exchange.services.ports import FundingRate

SECOND = timedelta(seconds=1)
METRICS_STEP = 5 * MINUTE
LARGEST_RATIO = Decimal(10_000)
"""Ratio columns hold less than this. A larger one means there was almost nothing to divide by."""
_MICROSECONDS = 10**14


def to_time(value: int | str) -> datetime:
    """Milliseconds, or microseconds as in some newer archives."""
    number = int(value)
    if number >= _MICROSECONDS:
        number //= 1000
    return datetime.fromtimestamp(number // 1000, UTC) + timedelta(milliseconds=number % 1000)


def to_milliseconds(time: datetime) -> int:
    return int(time.timestamp()) * 1000 + time.microsecond // 1000


def to_decimal(value: str) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise SourceError(f"not a number: {value!r}") from error
    if not number.is_finite():
        raise SourceError(f"not a number: {value!r}")
    return number


def to_optional(value: str | None) -> Decimal | None:
    """Missing values stay missing. They never become zero."""
    return to_decimal(value) if value else None


def to_ratio(value: str | None) -> Decimal | None:
    ratio = to_optional(value)
    return None if ratio is None or ratio >= LARGEST_RATIO else ratio


def to_candle(row: Sequence[str | int], *, mark: bool) -> Candle:
    """Row layout: open time, OHLC, volume, close time, quote volume, count, taker volumes."""
    open_time = to_time(row[0])
    open_, high, low, close = (to_decimal(str(value)) for value in row[1:5])
    if mark:
        return Candle(open_time, open_, high, low, close)
    return Candle(
        open_time,
        open_,
        high,
        low,
        close,
        volume=to_decimal(str(row[5])),
        quote_volume=to_decimal(str(row[7])),
        trade_count=int(row[8]),
        taker_buy_volume=to_decimal(str(row[9])),
        taker_buy_quote_volume=to_decimal(str(row[10])),
    )


def to_funding_rate(time: int | str, rate: str, mark_price: str | None) -> FundingRate:
    # Binance reports the time a few milliseconds late.
    mark = to_optional(mark_price)
    return FundingRate(floor_time(to_time(time), SECOND), to_decimal(rate), mark or None)
