"""Binance's public REST API for USDT futures. No key is needed or accepted."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx

from exchange.adapters.binance.parsing import (
    METRICS_STEP,
    SECOND,
    to_candle,
    to_funding_rate,
    to_milliseconds,
    to_optional,
    to_ratio,
    to_time,
)
from exchange.domain.candles import MINUTE, Candle
from exchange.services.errors import SourceError
from exchange.services.ports import Clock, FundingRate, MarketMetrics

log = logging.getLogger(__name__)

CANDLES_PER_REQUEST = 1500
FUNDING_RATES_PER_REQUEST = 1000
METRICS_PER_REQUEST = 500
SAFE_WEIGHT = 2000
"""Binance allows 2,400 a minute. Other programs on the same address use it too."""
ATTEMPTS = 3
FINISHED_FOR = SECOND
"""How long a minute must be over before its candle is trusted to be final."""

type Sleep = Callable[[float], Awaitable[None]]


class RequestBudget:
    """Slows down before the limit, and stays silent while Binance says so."""

    def __init__(self, sleep: Sleep = asyncio.sleep) -> None:
        self._sleep = sleep
        self._resume_at = 0.0

    async def wait(self) -> None:
        delay = self._resume_at - time.monotonic()
        if delay > 0:
            await self._sleep(delay)

    def update(self, response: httpx.Response) -> None:
        if response.status_code in (418, 429):
            self._pause(float(response.headers.get("Retry-After", 60)))
        elif int(response.headers.get("X-MBX-USED-WEIGHT-1M", 0)) >= SAFE_WEIGHT:
            self._pause(30)

    def _pause(self, seconds: float) -> None:
        log.warning("binance request limit reached", extra={"pause_seconds": seconds})
        self._resume_at = max(self._resume_at, time.monotonic() + seconds)


class BinanceRest:
    def __init__(self, http: httpx.AsyncClient, clock: Clock, sleep: Sleep = asyncio.sleep) -> None:
        self._http = http
        self._clock = clock
        self._sleep = sleep
        self._budget = RequestBudget(sleep)

    async def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        return await self._candles("/fapi/v1/klines", symbol, start, end, mark=False)

    async def mark_candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        return await self._candles("/fapi/v1/markPriceKlines", symbol, start, end, mark=True)

    async def _candles(
        self, path: str, symbol: str, start: datetime, end: datetime, *, mark: bool
    ) -> list[Candle]:
        found: list[Candle] = []
        while start <= end:
            rows = await self._get(
                path,
                symbol=symbol,
                interval="1m",
                startTime=to_milliseconds(start),
                endTime=to_milliseconds(end),
                limit=CANDLES_PER_REQUEST,
            )
            candles = [to_candle(row, mark=mark) for row in rows]
            newest = self._clock.now() - FINISHED_FOR - MINUTE
            found += [candle for candle in candles if candle.open_time <= newest]
            if len(rows) < CANDLES_PER_REQUEST:
                break
            start = candles[-1].open_time + MINUTE
        return found

    async def funding_rates(self, symbol: str, start: datetime, end: datetime) -> list[FundingRate]:
        found: dict[datetime, FundingRate] = {}
        while start <= end:
            rows = await self._get(
                "/fapi/v1/fundingRate",
                symbol=symbol,
                startTime=to_milliseconds(start),
                # The reported time can be a few milliseconds late.
                endTime=to_milliseconds(end) + 999,
                limit=FUNDING_RATES_PER_REQUEST,
            )
            for row in rows:
                rate = to_funding_rate(row["fundingTime"], row["fundingRate"], row.get("markPrice"))
                found.setdefault(rate.funding_time, rate)
            if len(rows) < FUNDING_RATES_PER_REQUEST:
                break
            start = to_time(rows[-1]["fundingTime"]) + SECOND
        return list(found.values())

    async def metrics(self, symbol: str, start: datetime, end: datetime) -> list[MarketMetrics]:
        found: list[MarketMetrics] = []
        window = METRICS_STEP * (METRICS_PER_REQUEST - 1)
        while start <= end:
            found += await self._metrics(symbol, start, min(end, start + window))
            start += window + METRICS_STEP
        return found

    async def _metrics(self, symbol: str, start: datetime, end: datetime) -> list[MarketMetrics]:
        interest, top_accounts, top_positions, accounts, taker = await asyncio.gather(
            self._metric("openInterestHist", symbol, start, end),
            self._metric("topLongShortAccountRatio", symbol, start, end),
            self._metric("topLongShortPositionRatio", symbol, start, end),
            self._metric("globalLongShortAccountRatio", symbol, start, end),
            self._metric("takerlongshortRatio", symbol, start, end),
        )
        # The taker ratio is selected by the end of its 5 minutes, like all others, but stamped
        # with the start. All others, and the archives, are stamped with the end.
        taker = {time + METRICS_STEP: row for time, row in taker.items()}
        times = sorted({*interest, *top_accounts, *top_positions, *accounts, *taker})
        return [
            MarketMetrics(
                time=time,
                open_interest=to_optional(interest.get(time, {}).get("sumOpenInterest")),
                open_interest_value=to_optional(interest.get(time, {}).get("sumOpenInterestValue")),
                top_account_ratio=self._ratio(top_accounts, time, "longShortRatio"),
                top_position_ratio=self._ratio(top_positions, time, "longShortRatio"),
                all_account_ratio=self._ratio(accounts, time, "longShortRatio"),
                taker_volume_ratio=self._ratio(taker, time, "buySellRatio"),
            )
            for time in times
        ]

    @staticmethod
    def _ratio(rows: dict[datetime, Any], time: datetime, name: str) -> Decimal | None:
        return to_ratio(rows.get(time, {}).get(name))

    async def _metric(
        self, name: str, symbol: str, start: datetime, end: datetime
    ) -> dict[datetime, Any]:
        rows = await self._get(
            f"/futures/data/{name}",
            symbol=symbol,
            period="5m",
            startTime=to_milliseconds(start),
            endTime=to_milliseconds(end),
            limit=METRICS_PER_REQUEST,
        )
        return {to_time(row["timestamp"]): row for row in rows}

    async def _get(self, path: str, **params: str | int) -> Any:
        problem = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                await self._sleep(2**attempt)
            await self._budget.wait()
            try:
                response = await self._http.get(path, params=params)
            except httpx.HTTPError as error:
                problem = f"{type(error).__name__}: {error}"
                continue
            self._budget.update(response)
            if response.is_success:
                try:
                    return response.json()
                except ValueError:
                    problem = "the answer is not JSON"
                    continue
            problem = f"HTTP {response.status_code}: {response.text[:200]}"
            if response.is_client_error and response.status_code not in (408, 418, 429):
                break
        raise SourceError(f"binance {path}: {problem}")
