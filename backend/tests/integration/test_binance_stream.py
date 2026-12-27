"""The live feed against a local WebSocket server that misbehaves."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal as D
from typing import Any

from websockets.asyncio.server import ServerConnection, serve

from exchange.adapters.binance.stream import BinanceLiveFeed, parse_message
from exchange.services.ports import (
    BookUpdate,
    CandleFinished,
    FeedInterrupted,
    LastPriceUpdate,
    MarkPriceUpdate,
)

AT = 1798369851163
KLINE: dict[str, Any] = {
    "t": 1798369800000, "T": 1798369859999, "o": "49800.00", "c": "49782.80", "h": "49808.90",
    "l": "49774.60", "v": "89.256", "n": 2832, "x": False, "q": "4444018.97100", "V": "39.436",
    "Q": "1963389.73630",
}  # fmt: skip


def message(stream: str, **data: Any) -> dict[str, Any]:
    return {"stream": f"btcusdt@{stream}", "data": data}


def trade(price: str) -> str:
    return json.dumps(message("aggTrade", e="aggTrade", E=AT, p=price, q="0.2", T=AT))


@asynccontextmanager
async def server(
    handler: Callable[[ServerConnection], Awaitable[None]], silence: float = 5
) -> AsyncIterator[BinanceLiveFeed]:
    async with serve(handler, "127.0.0.1", 0) as running:
        port = next(iter(running.sockets)).getsockname()[1]
        yield BinanceLiveFeed(
            f"ws://127.0.0.1:{port}",
            public_streams={},
            market_streams={"aggTrade": silence},
            first_delay=0.01,
        )


async def first_prices(feed: BinanceLiveFeed, count: int) -> tuple[list[D], int]:
    prices, interruptions = [], 0
    async with asyncio.timeout(5), aclosing(feed.updates("BTCUSDT")) as updates:
        async for update in updates:
            if isinstance(update, LastPriceUpdate):
                prices.append(update.price)
            interruptions += isinstance(update, FeedInterrupted)
            if len(prices) == count:
                break
    return prices, interruptions


async def test_the_address_names_every_stream() -> None:
    paths = []

    async def handler(socket: ServerConnection) -> None:
        assert socket.request is not None
        paths.append(socket.request.path)
        await socket.send(trade("1"))
        await socket.wait_closed()

    async with server(handler) as feed:
        await first_prices(feed, 1)
    assert paths == ["/market/stream?streams=btcusdt@aggTrade"]


async def test_a_cut_connection_is_opened_again_and_reported() -> None:
    connections = 0

    async def handler(socket: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        await socket.send(trade(str(connections)))
        socket.transport.abort()

    async with server(handler) as feed:
        prices, interruptions = await first_prices(feed, 3)
    assert prices == [D(1), D(2), D(3)]
    # Each connection reports that it opened, and the first two that they were lost.
    assert interruptions == 5


async def test_a_silent_stream_counts_as_broken() -> None:
    connections = 0

    async def handler(socket: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        if connections == 2:
            await socket.send(trade("7"))
        await socket.wait_closed()

    async with server(handler, silence=0.1) as feed:
        prices, _ = await first_prices(feed, 1)
    assert (prices, connections) == ([D(7)], 2)


async def test_nonsense_does_not_end_the_feed() -> None:
    connections = 0

    async def handler(socket: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        await socket.send("not json" if connections == 1 else trade("8"))
        await socket.wait_closed()

    async with server(handler) as feed:
        prices, _ = await first_prices(feed, 1)
    assert prices == [D(8)]


def test_messages() -> None:
    mark = message("markPrice@1s", e="markPriceUpdate", E=AT, p="49778.20", T=1798387200000)
    assert parse_message(mark) == MarkPriceUpdate(
        D("49778.20"),
        datetime(2026, 12, 27, 11, 10, 51, 163000, tzinfo=UTC),
        datetime(2026, 12, 27, 16, tzinfo=UTC),
    )
    book = parse_message(
        message("depth20@100ms", e="depthUpdate", E=AT, b=[["1.0", "2"]], a=[["1.1", "3"]])
    )
    assert isinstance(book, BookUpdate)
    assert (book.book.bids[0].price, book.book.asks[0].quantity) == (D("1.0"), D(3))
    assert parse_message(message("kline_1m", e="kline", E=AT, k=KLINE)) is None
    finished = parse_message(message("kline_1m", e="kline", E=AT, k=KLINE | {"x": True}))
    assert isinstance(finished, CandleFinished)
    assert finished.candle.trade_count == 2832
    assert finished.candle.close == D("49782.80")
