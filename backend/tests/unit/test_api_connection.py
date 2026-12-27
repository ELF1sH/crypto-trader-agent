"""A slow client loses old prices, but never account messages."""

import asyncio
import json
from typing import Any, cast

from fastapi import WebSocket

from exchange.api.websocket import LONGEST_QUEUE, TOO_SLOW, Connection
from exchange.services.accounts import Principal


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: int | None = None

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def close(self, code: int) -> None:
        self.closed = code


async def written(connection: Connection) -> None:
    task = asyncio.create_task(connection.write())
    await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_only_the_newest_price_is_kept() -> None:
    socket = FakeSocket()
    connection = Connection(cast("WebSocket", socket), Principal(None))
    for number in range(5):
        connection.send_newest({"channel": "ticker", "n": number})
        connection.send({"channel": "account:1", "n": number})
    await written(connection)
    assert [m["n"] for m in socket.sent if m["channel"] == "ticker"] == [4]
    assert [m["n"] for m in socket.sent if m["channel"] == "account:1"] == [0, 1, 2, 3, 4]


async def test_a_client_that_reads_far_too_slowly_is_disconnected() -> None:
    socket = FakeSocket()
    connection = Connection(cast("WebSocket", socket), Principal(None))
    for number in range(LONGEST_QUEUE + 1):
        connection.send({"channel": "account:1", "n": number})
    await written(connection)
    assert socket.closed == TOO_SLOW
