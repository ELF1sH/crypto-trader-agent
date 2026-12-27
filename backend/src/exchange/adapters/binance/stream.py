"""Binance's live streams. The client reconnects by itself and never trusts a silent stream."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from exchange.adapters.binance.parsing import to_decimal, to_time
from exchange.domain.candles import Candle
from exchange.domain.market import BookLevel, OrderBook
from exchange.services.ports import (
    BookUpdate,
    CandleFinished,
    FeedInterrupted,
    FeedUpdate,
    LastPriceUpdate,
    MarkPriceUpdate,
)

log = logging.getLogger(__name__)

# Seconds without a message after which a stream counts as broken. Binance accepts a wrong
# address and then simply sends nothing, so silence is the only sign.
PUBLIC_STREAMS = {"depth20@100ms": 5.0}
MARKET_STREAMS = {"aggTrade": 30.0, "markPrice@1s": 5.0, "kline_1m": 30.0}
LONGEST_DELAY = 15.0


def _levels(rows: list[list[str]]) -> tuple[BookLevel, ...]:
    return tuple(BookLevel(to_decimal(price), to_decimal(quantity)) for price, quantity in rows)


def parse_message(message: dict[str, Any]) -> FeedUpdate | None:
    data = message["data"]
    match data["e"]:
        case "aggTrade":
            return LastPriceUpdate(to_decimal(data["p"]), to_time(data["T"]))
        case "markPriceUpdate":
            return MarkPriceUpdate(to_decimal(data["p"]), to_time(data["E"]), to_time(data["T"]))
        case "depthUpdate":
            return BookUpdate(OrderBook(_levels(data["b"]), _levels(data["a"])), to_time(data["E"]))
        case "kline" if data["k"]["x"]:
            k = data["k"]
            return CandleFinished(
                Candle(
                    open_time=to_time(k["t"]),
                    open=to_decimal(k["o"]),
                    high=to_decimal(k["h"]),
                    low=to_decimal(k["l"]),
                    close=to_decimal(k["c"]),
                    volume=to_decimal(k["v"]),
                    quote_volume=to_decimal(k["q"]),
                    trade_count=int(k["n"]),
                    taker_buy_volume=to_decimal(k["V"]),
                    taker_buy_quote_volume=to_decimal(k["Q"]),
                )
            )
        case _:
            return None


class SilentStreamError(Exception):
    pass


class BinanceLiveFeed:
    def __init__(
        self,
        url: str,
        *,
        public_streams: dict[str, float] | None = None,
        market_streams: dict[str, float] | None = None,
        first_delay: float = 0.5,
    ) -> None:
        self._url = url.rstrip("/")
        self._groups = {
            "public": PUBLIC_STREAMS if public_streams is None else public_streams,
            "market": MARKET_STREAMS if market_streams is None else market_streams,
        }
        self._first_delay = first_delay

    async def updates(self, symbol: str) -> AsyncGenerator[FeedUpdate]:
        queue: asyncio.Queue[FeedUpdate] = asyncio.Queue()
        running = [
            asyncio.create_task(self._keep_connected(group, streams, symbol.lower(), queue))
            for group, streams in self._groups.items()
            if streams
        ]
        try:
            while True:
                yield await queue.get()
        finally:
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    async def _keep_connected(
        self, group: str, streams: dict[str, float], symbol: str, queue: asyncio.Queue[FeedUpdate]
    ) -> None:
        limits = {f"{symbol}@{stream}": limit for stream, limit in streams.items()}
        url = f"{self._url}/{group}/stream?streams={'/'.join(limits)}"
        delay = self._first_delay
        while True:
            started = time.monotonic()
            try:
                await self._read(url, limits, queue)
            except (OSError, WebSocketException, SilentStreamError) as error:
                log.warning(
                    "live stream interrupted",
                    extra={"streams": group, "error": f"{type(error).__name__}: {error}"},
                )
            except Exception:
                # Nothing may end this task, or the feed would stop for good.
                log.exception("live stream failed", extra={"streams": group})
            queue.put_nowait(FeedInterrupted())
            if time.monotonic() - started > LONGEST_DELAY:
                delay = self._first_delay
            await asyncio.sleep(delay)
            delay = min(delay * 2, LONGEST_DELAY)

    @staticmethod
    async def _read(url: str, limits: dict[str, float], queue: asyncio.Queue[FeedUpdate]) -> None:
        async with connect(url, open_timeout=10, close_timeout=1, max_queue=1024) as socket:
            log.info("live stream connected", extra={"streams": list(limits)})
            queue.put_nowait(FeedInterrupted())
            seen = dict.fromkeys(limits, time.monotonic())
            shortest = min(limits.values())
            while True:
                message: dict[str, Any] | None = None
                try:
                    async with asyncio.timeout(shortest / 2):
                        message = json.loads(await socket.recv())
                except TimeoutError:
                    pass
                now = time.monotonic()
                if message is not None:
                    seen[message["stream"]] = now
                    update = parse_message(message)
                    if update is not None:
                        queue.put_nowait(update)
                for stream, limit in limits.items():
                    if now - seen[stream] > limit:
                        raise SilentStreamError(stream)
