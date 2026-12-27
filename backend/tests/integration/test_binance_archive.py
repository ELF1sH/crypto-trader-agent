import hashlib
import io
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal as D

import httpx
import pytest

from exchange.adapters.binance.archive import BinanceArchive
from exchange.services.errors import SourceError

MONTH = date(2020, 1, 1)
OLD = (
    "1577836800000,7189.43,7190.52,7177,7182.44,246.092,"
    "1577836859999,1767430.1,336,46.6,334813.1,0\n"
)
HEADER = (
    "open_time,open,high,low,close,volume,"
    "close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore\n"
)
METRICS = """\
create_time,symbol,sum_open_interest,sum_open_interest_value,count_toptrader_long_short_ratio,\
sum_toptrader_long_short_ratio,count_long_short_ratio,sum_taker_long_short_vol_ratio
2026-12-25 02:15:00,BTCUSDT,114672.50,5670417616.89,1.76,1.98,1.59,0.79
2026-12-25 00:00:00,BTCUSDT,114393.83,5626495092.62,,2.08,1.61,99999
2026-12-25 02:15:00,BTCUSDT,114672.50,5670417616.89,1.76,1.98,1.59,0.79
"""


def zipped(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("data.csv", text)
    return buffer.getvalue()


def archive(text: str | None, checksum: str | None = None) -> BinanceArchive:
    def handler(request: httpx.Request) -> httpx.Response:
        if text is None:
            return httpx.Response(404)
        content = zipped(text)
        if request.url.path.endswith(".CHECKSUM"):
            found = checksum or hashlib.sha256(content).hexdigest()
            return httpx.Response(200, text=f"{found}  data.zip\n")
        return httpx.Response(200, content=content)

    transport = httpx.MockTransport(handler)
    return BinanceArchive(httpx.AsyncClient(transport=transport, base_url="https://archive.test"))


@pytest.mark.parametrize("text", [OLD, HEADER + OLD], ids=["without header", "with header"])
async def test_candles(text: str) -> None:
    found = await archive(text).candles("BTCUSDT", MONTH)
    assert found is not None
    (candle,) = found
    assert candle.open_time == datetime(2020, 1, 1, tzinfo=UTC)
    assert (candle.low, candle.trade_count) == (D(7177), 336)


async def test_metrics_are_cleaned() -> None:
    found = await archive(METRICS).metrics("BTCUSDT", date(2026, 12, 25))
    assert found is not None
    late, early = found
    assert late.open_interest == D("114672.50")
    assert early.top_account_ratio is None
    assert early.taker_volume_ratio is None
    assert early.top_position_ratio == D("2.08")


async def test_a_missing_file_is_not_an_error() -> None:
    assert await archive(None).mark_candles("BTCUSDT", MONTH) is None


async def test_a_damaged_file_is_refused() -> None:
    with pytest.raises(SourceError, match="checksum"):
        await archive(OLD, checksum="0" * 64).candles("BTCUSDT", MONTH)
