"""The real API on a real port, next to an engine with a scripted market."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import asyncpg
import httpx
import pytest
import uvicorn
from sqlalchemy import URL
from websockets.asyncio.client import ClientConnection, connect

from exchange.adapters.db.storage import SqlStorage
from exchange.adapters.notifications.postgres import PostgresListener
from exchange.api.app import create_app
from exchange.bootstrap import API_CHANNELS, ENGINE_CHANNELS, ApiParts
from exchange.services.queries import AccountQueries, MarketQueries
from tests.conftest import plain
from tests.fakes import FakeClock
from tests.integration.engine_kit import ADMIN_KEY, EngineKit, check_books
from tests.unit.builders import BTC


@dataclass
class Exchange:
    kit: EngineKit
    admin: httpx.AsyncClient
    url: str

    def client(self, key: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.url, headers={"X-API-Key": key} if key else {})

    async def account(self, **fields: Any) -> tuple[UUID, str]:
        """A new account and its API key."""
        name = f"account {len(await self.kit.owner.fetch('SELECT 1 FROM accounts'))}"
        created = await self.admin.post("/accounts", json={"name": name} | fields)
        assert created.status_code == 201, created.text
        account_id = UUID(created.json()["id"])
        key = await self.admin.post(f"/accounts/{account_id}/api-keys", json={"name": "test"})
        assert key.status_code == 201, key.text
        return account_id, key.json()["key"]

    async def price(self, price: str, mark: str | None = None) -> None:
        """A new price that has reached both the engine and the API."""
        self.kit.price(price, mark)
        await self.kit.status.report()
        await self.kit.settle()

    @asynccontextmanager
    async def socket(self, key: str) -> AsyncIterator[Socket]:
        address = self.url.replace("http://", "ws://") + "/ws"
        async with connect(address, additional_headers={"X-API-Key": key}) as connection:
            yield Socket(connection)


@dataclass
class Socket:
    connection: ClientConnection

    async def subscribe(self, *channels: str) -> None:
        await self.send(action="subscribe", channels=channels)

    async def send(self, **message: Any) -> None:
        await self.connection.send(json.dumps(message))

    async def read(self) -> dict[str, Any]:
        async with asyncio.timeout(5):
            message: dict[str, Any] = json.loads(await self.connection.recv())
            return message

    async def wait_for(self, kind: str) -> dict[str, Any]:
        while True:
            message = await self.read()
            if message["type"] == kind:
                return message


@pytest.fixture
async def exchange(
    storage: SqlStorage, clock: FakeClock, owner: asyncpg.Connection, app_url: URL
) -> AsyncIterator[Exchange]:
    clock.advance(seconds=10)
    clock.ticking = True
    kit = EngineKit.build(storage, clock, owner)

    @asynccontextmanager
    async def open_parts() -> AsyncIterator[ApiParts]:
        yield ApiParts(
            clock=clock,
            storage=storage,
            live=kit.live,
            listener=PostgresListener(plain(app_url), API_CHANNELS),
            accounts=kit.accounts,
            orders=kit.orders,
            account_queries=AccountQueries(storage, kit.accounts),
            market_queries=MarketQueries(storage, clock),
            instrument=BTC,
            free_disk_bytes=lambda: 123,
        )

    server = uvicorn.Server(
        uvicorn.Config(create_app(open_parts), host="127.0.0.1", port=0, log_config=None)
    )
    serving = asyncio.create_task(server.serve())
    engine_listener = PostgresListener(plain(app_url), ENGINE_CHANNELS)
    async with asyncio.timeout(10):
        while not server.started:  # noqa: ASYNC110 - uvicorn offers nothing to wait on
            await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/api/v1"
    async with (
        httpx.AsyncClient(base_url=url, headers={"X-API-Key": ADMIN_KEY}) as admin,
        kit.running("100000"),
    ):
        listening = asyncio.create_task(engine_listener.run(kit.loop.on_event, kit.loop.on_connect))
        found = Exchange(kit, admin, url)
        await found.price("100000")
        yield found
        listening.cancel()
        await asyncio.gather(listening, return_exceptions=True)
    server.should_exit = True
    await serving
    await check_books(owner)
