"""Postgres LISTEN/NOTIFY and the engine's lock. Both need a connection of their own."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

import asyncpg

from exchange.services.events import Channel, decode
from exchange.services.ports import EventHandler

log = logging.getLogger(__name__)

RECONNECT_DELAY = 1.0
CHECK_INTERVAL = 5.0
ENGINE_LOCK_KEY = 6_011_227


class EngineAlreadyRunningError(Exception):
    pass


class PostgresListener:
    def __init__(self, dsn: str, channels: frozenset[Channel]) -> None:
        self._dsn = dsn
        self._channels = channels

    async def run(self, on_event: EventHandler, on_connect: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await self._listen(on_event, on_connect)
            except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:
                log.warning("notification connection lost", extra={"error": repr(error)})
            await asyncio.sleep(RECONNECT_DELAY)

    async def _listen(
        self, on_event: EventHandler, on_connect: Callable[[], Awaitable[None]]
    ) -> None:
        received: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()

        def receive(_connection: Any, _pid: int, channel: str, payload: object) -> None:
            received.put_nowait((channel, str(payload)))

        connection = await asyncpg.connect(self._dsn, timeout=10)
        try:
            connection.add_termination_listener(lambda _: received.put_nowait(None))
            for channel in self._channels:
                await connection.add_listener(channel.value, receive)
            await on_connect()
            while True:
                try:
                    async with asyncio.timeout(CHECK_INTERVAL):
                        notification = await received.get()
                except TimeoutError:
                    # Silence is normal, but a dead connection is silent too. This fails if it is.
                    await connection.fetchval("SELECT 1", timeout=CHECK_INTERVAL)
                    continue
                if notification is None:
                    return
                try:
                    await on_event(decode(*notification))
                except Exception:
                    # One bad notification must not stop the others.
                    log.exception("notification failed", extra={"channel": notification[0]})
        finally:
            connection.terminate()


class PostgresEngineLock:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def hold(self) -> AbstractAsyncContextManager[Awaitable[None]]:
        return self._hold()

    @asynccontextmanager
    async def _hold(self) -> AsyncIterator[Awaitable[None]]:
        connection = await asyncpg.connect(self._dsn, timeout=10)
        try:
            if not await connection.fetchval("SELECT pg_try_advisory_lock($1)", ENGINE_LOCK_KEY):
                raise EngineAlreadyRunningError("another engine is already running")
            check = asyncio.create_task(self._until_lost(connection))
            try:
                yield check
            finally:
                check.cancel()
        finally:
            connection.terminate()

    @staticmethod
    async def _until_lost(connection: asyncpg.Connection) -> None:
        try:
            while True:
                await asyncio.sleep(CHECK_INTERVAL)
                await connection.fetchval("SELECT 1", timeout=CHECK_INTERVAL)
        except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:
            log.critical("engine lock lost", extra={"error": repr(error)})
