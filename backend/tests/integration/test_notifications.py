import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal as D
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy import URL

from exchange.adapters.db.storage import SqlStorage
from exchange.adapters.notifications import postgres
from exchange.adapters.notifications.postgres import (
    EngineAlreadyRunningError,
    PostgresEngineLock,
    PostgresListener,
)
from exchange.domain.market import OrderBook
from exchange.services.events import (
    MAX_PAYLOAD_BYTES,
    AccountUpdated,
    CandleSaved,
    Channel,
    EngineStatus,
    EngineStatusChanged,
    Event,
    MarketTick,
    OrderCancelled,
    OrderCreated,
    RecoveryFinished,
    account_updates,
    decode,
    encode,
)
from tests.conftest import plain
from tests.unit.builders import NOW, levels

BOOK = OrderBook(
    levels(*[("1234567.10000000", "12345.67800000")] * 20),
    levels(*[("1234567.20000000", "12345.67800000")] * 20),
)


@pytest.mark.parametrize(
    "event",
    [
        OrderCreated(uuid4()),
        OrderCancelled(uuid4(), uuid4()),
        AccountUpdated(uuid4(), (uuid4(), uuid4()), (), (uuid4(),)),
        RecoveryFinished(uuid4(), NOW),
        CandleSaved(1, NOW),
        EngineStatusChanged(EngineStatus.RECOVERING),
        MarketTick(1, NOW, D("100000.10"), D("100000.12345678"), BOOK),
    ],
    ids=lambda event: type(event).__name__,
)
def test_events_survive_the_trip_and_fit(event: Event) -> None:
    channel, payload = encode(event)
    assert decode(channel, payload) == event
    assert len(payload) <= MAX_PAYLOAD_BYTES / 2


def test_a_huge_change_is_split() -> None:
    account_id, ids = uuid4(), [uuid4() for _ in range(500)]
    events = list(account_updates(account_id, ids[:5], [], ids))
    assert [i for event in events for i in event.trade_ids] == ids
    assert [i for event in events for i in event.order_ids] == ids[:5]
    assert all(len(encode(event)[1]) <= MAX_PAYLOAD_BYTES for event in events)
    assert list(account_updates(account_id, [], [], [])) == [AccountUpdated(account_id)]


@asynccontextmanager
async def listening(url: URL) -> AsyncIterator[tuple[asyncio.Queue[Event], asyncio.Queue[None]]]:
    events: asyncio.Queue[Event] = asyncio.Queue()
    connects: asyncio.Queue[None] = asyncio.Queue()
    listener = PostgresListener(plain(url), frozenset(Channel))
    task = asyncio.create_task(listener.run(events.put, lambda: connects.put(None)))
    try:
        async with asyncio.timeout(10):
            await connects.get()
            yield events, connects
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_events_arrive_only_after_a_commit(storage: SqlStorage, app_url: URL) -> None:
    async with listening(app_url) as (events, _):
        with pytest.raises(RuntimeError):
            async with storage.begin() as tx:
                await tx.events.publish(EngineStatusChanged(EngineStatus.STALE))
                raise RuntimeError
        async with storage.begin() as tx:
            await tx.events.publish(EngineStatusChanged(EngineStatus.LIVE))
            await asyncio.sleep(0.05)
            assert events.empty()
        assert await events.get() == EngineStatusChanged(EngineStatus.LIVE)


async def test_the_listener_connects_again(
    storage: SqlStorage, app_url: URL, owner: asyncpg.Connection
) -> None:
    async with listening(app_url) as (events, connects):
        await owner.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND query LIKE 'LISTEN%'"
        )
        await connects.get()
        async with storage.begin() as tx:
            await tx.events.publish(CandleSaved(1, NOW))
        assert await events.get() == CandleSaved(1, NOW)


async def test_the_listener_notices_a_connection_that_died_silently(
    storage: SqlStorage, app_url: URL, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing arrives and nothing closes, as after a lost network."""
    monkeypatch.setattr(postgres, "CHECK_INTERVAL", 0.2)
    pipes: list[asyncio.Task[None]] = []
    writers: list[asyncio.StreamWriter] = []

    async def copy(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> None:
        while data := await source.read(65536):
            target.write(data)

    async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        answers, upstream = await asyncio.open_connection(app_url.host, app_url.port)
        writers.extend((writer, upstream))
        pipes.append(asyncio.create_task(copy(reader, upstream)))
        pipes.append(asyncio.create_task(copy(answers, writer)))

    proxy = await asyncio.start_server(forward, "127.0.0.1", 0)
    port = proxy.sockets[0].getsockname()[1]
    try:
        async with listening(app_url.set(host="127.0.0.1", port=port)) as (events, connects):
            await asyncio.sleep(0.5)
            assert connects.empty(), "silence alone is not a reason to connect again"
            for pipe in pipes:
                pipe.cancel()
            await connects.get()
            async with storage.begin() as tx:
                await tx.events.publish(CandleSaved(1, NOW))
            assert await events.get() == CandleSaved(1, NOW)
    finally:
        proxy.close()
        for pipe in pipes:
            pipe.cancel()
        for writer in writers:
            writer.close()
        waiting = (*pipes, *(writer.wait_closed() for writer in writers))
        await asyncio.gather(*waiting, return_exceptions=True)


async def test_only_one_engine_can_run(app_url: URL) -> None:
    lock = PostgresEngineLock(plain(app_url))
    async with lock.hold():
        with pytest.raises(EngineAlreadyRunningError):
            async with lock.hold():
                pass
    async with lock.hold():
        pass
