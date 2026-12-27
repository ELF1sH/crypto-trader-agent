import json
from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from exchange.domain.candles import Candle
from exchange.domain.indicators import parse_indicator

REFERENCE: dict[str, Any] = json.loads(
    (Path(__file__).parents[1] / "data" / "talib_reference.json").read_text()
)
"""400 real hourly candles, with the last 20 values that TA-Lib calculated from them."""

CANDLES = [
    Candle(datetime.fromtimestamp(time / 1000, UTC), D(open_), D(high), D(low), D(close))
    for time, open_, high, low, close in REFERENCE["candles"]
]


@pytest.mark.parametrize("name", ["sma_20", "ema_20", "rsi_14", "atr_14", "macd_12_26_9"])
def test_indicators_match_talib(name: str) -> None:
    for output, values in parse_indicator(name).calculate(CANDLES).items():
        assert len(values) == len(CANDLES)
        for value, expected in zip(values[-20:], REFERENCE["expected"][output], strict=True):
            assert value is not None
            assert abs(value - D(expected)) < D("0.00001"), output


@pytest.mark.parametrize("name", ["sma_20", "ema_20", "rsi_14", "atr_14", "macd_12_26_9"])
def test_values_are_empty_until_there_are_enough_candles(name: str) -> None:
    for values in parse_indicator(name).calculate(CANDLES[:10]).values():
        assert values == [None] * 10
    for values in parse_indicator(name).calculate([]).values():
        assert values == []


@pytest.mark.parametrize(
    "name", ["", "sma", "sma_0", "sma_501", "ema_-1", "vwap_10", "macd_26_12_9", "rsi_14 "]
)
def test_unknown_indicators_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match=r"indicator|range"):
        parse_indicator(name)
