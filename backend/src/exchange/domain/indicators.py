"""Technical indicators over finished candles. Each result lines up with its input candle.

A value is None until there are enough candles. Averages start from a simple average of the
first N values, and RSI and ATR use Wilder's smoothing, like TA-Lib.
"""

import itertools
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from exchange.domain.candles import Candle
from exchange.domain.formulas import ZERO, to_amount

type Series = list[Decimal | None]

MAX_LENGTH = 500
_HUNDRED = Decimal(100)


def sma(values: Sequence[Decimal], length: int) -> Series:
    result: Series = []
    total = ZERO
    for index, value in enumerate(values):
        total += value
        if index >= length:
            total -= values[index - length]
        result.append(total / length if index >= length - 1 else None)
    return result


def _smooth(values: Sequence[Decimal], length: int, weight: Decimal) -> Series:
    result: Series = [None] * min(length - 1, len(values))
    if len(values) < length:
        return result
    current = sum(values[:length], ZERO) / length
    result.append(current)
    for value in values[length:]:
        current += (value - current) * weight
        result.append(current)
    return result


def ema(values: Sequence[Decimal], length: int) -> Series:
    return _smooth(values, length, Decimal(2) / (length + 1))


def _wilder(values: Sequence[Decimal], length: int) -> Series:
    return _smooth(values, length, Decimal(1) / length)


def rsi(values: Sequence[Decimal], length: int) -> Series:
    changes = [after - before for before, after in itertools.pairwise(values)]
    gains = _wilder([max(change, ZERO) for change in changes], length)
    losses = _wilder([max(-change, ZERO) for change in changes], length)
    result: Series = [None] if values else []
    for gain, loss in zip(gains, losses, strict=True):
        if gain is None or loss is None:
            result.append(None)
        elif gain + loss == ZERO:
            result.append(ZERO)
        else:
            result.append(_HUNDRED * gain / (gain + loss))
    return result


def atr(candles: Sequence[Candle], length: int) -> Series:
    ranges = [
        max(
            candle.high - candle.low,
            abs(candle.high - previous.close),
            abs(candle.low - previous.close),
        )
        for previous, candle in itertools.pairwise(candles)
    ]
    return ([None] if candles else []) + _wilder(ranges, length)


def macd(
    values: Sequence[Decimal], fast: int, slow: int, signal: int
) -> tuple[Series, Series, Series]:
    """MACD line, signal line and histogram."""
    line: Series = [
        None if quick is None or steady is None else quick - steady
        for quick, steady in zip(ema(values, fast), ema(values, slow), strict=True)
    ]
    known = [value for value in line if value is not None]
    padding: Series = [None] * (len(line) - len(known))
    signal_line = padding + ema(known, signal)
    histogram: Series = [
        None if value is None or average is None else value - average
        for value, average in zip(line, signal_line, strict=True)
    ]
    return line, signal_line, histogram


@dataclass(frozen=True, slots=True)
class Indicator:
    name: str
    warm_up: int
    """Earlier candles to load, so the first returned value no longer depends on the start."""
    calculate: Callable[[Sequence[Candle]], dict[str, Series]]


def _closes(candles: Sequence[Candle]) -> list[Decimal]:
    return [candle.close for candle in candles]


def parse_indicator(name: str) -> Indicator:
    """Turn a name such as `rsi_14` or `macd_12_26_9` into a calculation."""
    match = re.fullmatch(r"(sma|ema|rsi|atr)_(\d{1,3})|macd_(\d{1,3})_(\d{1,3})_(\d{1,3})", name)
    if match is None:
        raise ValueError(f"unknown indicator: {name}")
    if match[1] is None:
        fast, slow, signal = int(match[3]), int(match[4]), int(match[5])
        if not (1 <= fast < slow <= MAX_LENGTH and 1 <= signal <= MAX_LENGTH):
            raise ValueError(f"lengths out of range: {name}")

        def calculate_macd(candles: Sequence[Candle]) -> dict[str, Series]:
            line, signal_line, histogram = macd(_closes(candles), fast, slow, signal)
            return {name: line, f"{name}_signal": signal_line, f"{name}_histogram": histogram}

        return Indicator(name, (slow + signal) * 10, calculate_macd)

    kind, length = match[1], int(match[2])
    if not 1 <= length <= MAX_LENGTH:
        raise ValueError(f"length out of range: {name}")
    if kind == "sma":
        return Indicator(name, length, lambda candles: {name: sma(_closes(candles), length)})
    if kind == "ema":
        return Indicator(name, length * 10, lambda candles: {name: ema(_closes(candles), length)})
    if kind == "rsi":
        return Indicator(name, length * 20, lambda candles: {name: rsi(_closes(candles), length)})
    return Indicator(name, length * 20, lambda candles: {name: atr(candles, length)})


def rounded(series: Series) -> Series:
    return [None if value is None else to_amount(value) for value in series]
