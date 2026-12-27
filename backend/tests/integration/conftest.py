from collections.abc import AsyncIterator

import asyncpg
import pytest

from exchange.adapters.db.storage import SqlStorage
from tests.fakes import FakeClock
from tests.integration.engine_kit import EngineKit, check_books


@pytest.fixture
async def kit(
    storage: SqlStorage, clock: FakeClock, owner: asyncpg.Connection
) -> AsyncIterator[EngineKit]:
    clock.advance(seconds=10)
    clock.ticking = True
    yield EngineKit.build(storage, clock, owner)
    await check_books(owner)
