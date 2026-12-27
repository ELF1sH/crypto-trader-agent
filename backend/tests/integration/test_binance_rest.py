"""Real Binance answers, recorded on 2026-12-27 and shortened."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import httpx
import pytest

from exchange.adapters.binance.rest import BinanceRest
from exchange.services.errors import SourceError
from exchange.services.ports import FundingRate, MarketMetrics
from tests.fakes import FakeClock

START = datetime(2026, 12, 27, 11, 9, tzinfo=UTC)
KLINES = [
    [1798369740000, "49808.10", "49826.70", "49800.00", "49800.10", "56.787", 1798369799999,
     "2828629.31650", 1570, "21.825", "1087160.19930", "0"],
    [1798369800000, "49800.00", "49808.90", "49800.00", "49808.40", "5.798", 1798369859999,
     "288768.02510", 179, "5.726", "285182.28060", "0"],
]  # fmt: skip


async def no_sleep(_seconds: float) -> None:
    return


def client(
    handler: Callable[[httpx.Request], httpx.Response], clock: FakeClock | None = None
) -> BinanceRest:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://binance.test"
    )
    return BinanceRest(http, clock or FakeClock(START + timedelta(hours=1)), no_sleep)


async def test_candles() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/fapi/v1/klines"
        assert request.url.params["startTime"] == "1798369740000"
        return httpx.Response(200, json=KLINES)

    first, second = await client(handler).candles("BTCUSDT", START, START + timedelta(minutes=1))
    assert (first.open_time, second.open_time) == (START, START + timedelta(minutes=1))
    assert (first.open, first.high, first.low, first.close) == (
        D("49808.10"), D("49826.70"), D("49800.00"), D("49800.10"),
    )  # fmt: skip
    assert (first.volume, first.quote_volume, first.trade_count) == (
        D("56.787"), D("2828629.31650"), 1570,
    )  # fmt: skip
    assert (first.taker_buy_volume, first.taker_buy_quote_volume) == (
        D("21.825"), D("1087160.19930"),
    )  # fmt: skip


async def test_an_unfinished_candle_is_left_out() -> None:
    clock = FakeClock(START + timedelta(seconds=90))
    rest = client(lambda _: httpx.Response(200, json=KLINES), clock)
    found = await rest.candles("BTCUSDT", START, START + timedelta(minutes=5))
    assert [candle.open_time for candle in found] == [START]


async def test_long_ranges_are_read_in_pages() -> None:
    starts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        start, limit = int(request.url.params["startTime"]), int(request.url.params["limit"])
        starts.append(start)
        count = min(limit, (int(request.url.params["endTime"]) - start) // 60_000 + 1)
        return httpx.Response(
            200, json=[[start + n * 60_000, *KLINES[0][1:]] for n in range(count)]
        )

    clock = FakeClock(START + timedelta(days=9))
    found = await client(handler, clock).mark_candles(
        "BTCUSDT", START, START + timedelta(minutes=3999)
    )
    assert len(starts) == 3
    assert [candle.open_time for candle in found] == [
        START + timedelta(minutes=n) for n in range(4000)
    ]
    assert found[0].volume is None


async def test_funding_time_is_rounded_down_to_the_second() -> None:
    rows = [
        {"symbol": "BTCUSDT", "fundingTime": 1798329600001, "fundingRate": "0.00006566",
         "markPrice": "49324.24045652"},
        {"symbol": "BTCUSDT", "fundingTime": 1798358400000, "fundingRate": "0.00005067",
         "markPrice": ""},
    ]  # fmt: skip
    rest = client(lambda _: httpx.Response(200, json=rows))
    assert await rest.funding_rates("BTCUSDT", START - timedelta(days=1), START) == [
        FundingRate(datetime(2026, 12, 27, 0, tzinfo=UTC), D("0.00006566"), D("49324.24045652")),
        FundingRate(datetime(2026, 12, 27, 8, tzinfo=UTC), D("0.00005067"), None),
    ]


async def test_metrics_are_joined_and_the_taker_ratio_is_moved_to_the_end_of_its_window() -> None:
    at = 1798369200000
    answers: dict[str, Any] = {
        "openInterestHist": {
            "sumOpenInterest": "118865.861",
            "sumOpenInterestValue": "5915652299.6",
        },
        "topLongShortAccountRatio": {"longShortRatio": "1.4207"},
        "topLongShortPositionRatio": {"longShortRatio": "1.8407"},
        "globalLongShortAccountRatio": {"longShortRatio": "1.3020"},
        "takerlongshortRatio": {"buySellRatio": "0.8028"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        """Checked against Binance: every metric is selected by the end of its 5 minutes."""
        name = request.url.path.rsplit("/", 1)[1]
        first, last = (int(request.url.params[key]) for key in ("startTime", "endTime"))
        shift = 300_000 if name == "takerlongshortRatio" else 0
        times = [time for time in range(at, at + 1_500_000, 300_000) if first <= time <= last]
        rows = [answers[name] | {"timestamp": time - shift} for time in times]
        return httpx.Response(200, json=[] if name == "topLongShortAccountRatio" else rows)

    moments = [datetime.fromtimestamp(at / 1000, UTC) + timedelta(minutes=5 * n) for n in range(3)]
    values = D("118865.861"), D("5915652299.6"), None, D("1.8407"), D("1.3020"), D("0.8028")
    for wanted in (moments, moments[1:2]):
        found = await client(handler).metrics("BTCUSDT", wanted[0], wanted[-1])
        assert found == [MarketMetrics(moment, *values) for moment in wanted]


async def test_temporary_errors_are_retried() -> None:
    answers: Iterator[httpx.Response | Exception] = iter(
        [httpx.ConnectError("down"), httpx.Response(503), httpx.Response(200, json=KLINES)]
    )

    def handler(_: httpx.Request) -> httpx.Response:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert len(await client(handler).candles("BTCUSDT", START, START)) == 2


@pytest.mark.parametrize(("status", "requests"), [(400, 1), (500, 3)])
async def test_lasting_errors_are_reported(status: int, requests: int) -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, text="no")

    with pytest.raises(SourceError, match=str(status)):
        await client(handler).candles("BTCUSDT", START, START)
    assert len(seen) == requests


async def test_the_client_pauses_when_the_limit_is_near() -> None:
    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[], headers={"X-MBX-USED-WEIGHT-1M": "2100"})

    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://binance.test"
    )
    rest = BinanceRest(http, FakeClock(START), sleep)
    await rest.candles("BTCUSDT", START, START)
    assert pauses == []
    await rest.candles("BTCUSDT", START, START)
    assert len(pauses) == 1
    assert 25 < pauses[0] <= 30
