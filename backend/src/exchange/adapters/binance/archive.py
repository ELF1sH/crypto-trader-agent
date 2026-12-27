"""Binance's public archive files. Every file is checked against its published checksum."""

import asyncio
import csv
import hashlib
import io
import zipfile
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime

import httpx

from exchange.adapters.binance.parsing import (
    METRICS_STEP,
    to_candle,
    to_optional,
    to_ratio,
)
from exchange.domain.candles import Candle, floor_time
from exchange.services.errors import SourceError
from exchange.services.ports import MarketMetrics

ATTEMPTS = 4


def _rows(content: bytes) -> list[list[str]]:
    """Rows without the header, which older files do not have."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        (name,) = archive.namelist()
        text = archive.read(name).decode()
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    has_header = bool(rows) and not rows[0][0][:1].isdigit()
    return rows[1:] if has_header else rows


def _candles(content: bytes, *, mark: bool) -> list[Candle]:
    found = {
        candle.open_time: candle for candle in (to_candle(r, mark=mark) for r in _rows(content))
    }
    return sorted(found.values(), key=lambda candle: candle.open_time)


def _metrics(content: bytes) -> list[MarketMetrics]:
    """These files are not sorted, and some rows appear more than once."""
    found: dict[datetime, MarketMetrics] = {}
    for time, _symbol, interest, value, top_accounts, top_positions, accounts, taker, *_ in _rows(
        content
    ):
        moment = floor_time(datetime.fromisoformat(time).replace(tzinfo=UTC), METRICS_STEP)
        found.setdefault(
            moment,
            MarketMetrics(
                time=moment,
                open_interest=to_optional(interest),
                open_interest_value=to_optional(value),
                top_account_ratio=to_ratio(top_accounts),
                top_position_ratio=to_ratio(top_positions),
                all_account_ratio=to_ratio(accounts),
                taker_volume_ratio=to_ratio(taker),
            ),
        )
    return list(found.values())


class BinanceArchive:
    def __init__(
        self,
        http: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._http = http
        self._sleep = sleep

    async def candles(self, symbol: str, month: date) -> list[Candle] | None:
        name = f"{symbol}-1m-{month:%Y-%m}"
        return await self._load(
            f"monthly/klines/{symbol}/1m/{name}.zip", lambda c: _candles(c, mark=False)
        )

    async def mark_candles(self, symbol: str, month: date) -> list[Candle] | None:
        name = f"{symbol}-1m-{month:%Y-%m}"
        return await self._load(
            f"monthly/markPriceKlines/{symbol}/1m/{name}.zip", lambda c: _candles(c, mark=True)
        )

    async def metrics(self, symbol: str, day: date) -> list[MarketMetrics] | None:
        name = f"{symbol}-metrics-{day:%Y-%m-%d}"
        return await self._load(f"daily/metrics/{symbol}/{name}.zip", _metrics)

    async def _load[T](self, path: str, parse: Callable[[bytes], list[T]]) -> list[T] | None:
        content, checksum = await asyncio.gather(self._get(path), self._get(f"{path}.CHECKSUM"))
        if content is None or checksum is None:
            return None
        if hashlib.sha256(content).hexdigest() != checksum.split()[0].decode():
            raise SourceError(f"archive {path}: the checksum does not match")
        try:
            return await asyncio.to_thread(parse, content)
        except (ValueError, IndexError, zipfile.BadZipFile) as error:
            raise SourceError(f"archive {path}: {type(error).__name__}: {error}") from error

    async def _get(self, path: str) -> bytes | None:
        problem = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                await self._sleep(2**attempt)
            try:
                response = await self._http.get(path)
            except httpx.HTTPError as error:
                problem = f"{type(error).__name__}: {error}"
                continue
            if response.is_success:
                return response.content
            if response.status_code == 404:
                return None
            problem = f"HTTP {response.status_code}"
        raise SourceError(f"archive {path}: {problem}")
