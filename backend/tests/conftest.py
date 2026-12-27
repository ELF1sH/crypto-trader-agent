"""Database tests run against a real Postgres, in a database of their own.

Start one with `docker compose -f compose.test.yaml up -d --wait`.
"""

import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from exchange.adapters.db.models import Base
from exchange.adapters.db.storage import SqlStorage
from tests.fakes import FakeClock
from tests.unit.builders import new_id

BACKEND = Path(__file__).parents[1]
ADMIN_URL = make_url(
    os.environ.get(
        "TEST_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/postgres"
    )
)
APP_PASSWORD = "test-password"


def plain(url: URL) -> str:
    """The same address for asyncpg used directly."""
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


async def migrate(url: URL, revision: str, *, down: bool = False) -> None:
    def run(connection: Connection) -> None:
        config = Config(toml_file=str(BACKEND / "pyproject.toml"))
        config.attributes["connection"] = connection
        (command.downgrade if down else command.upgrade)(config, revision)

    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(run)
    await engine.dispose()


@asynccontextmanager
async def role_lock() -> AsyncIterator[asyncpg.Connection]:
    """The application's role belongs to the whole server, which several test runs can share."""
    connection = await asyncpg.connect(plain(ADMIN_URL))
    try:
        await connection.execute("SELECT pg_advisory_lock(1)")
        yield connection
    finally:
        await connection.close()


@pytest.fixture(scope="session")
async def empty_database() -> AsyncIterator[URL]:
    name = f"test_{secrets.token_hex(6)}"
    connection = await asyncpg.connect(plain(ADMIN_URL))
    await connection.execute(f"CREATE DATABASE {name}")
    yield ADMIN_URL.set(database=name)
    await connection.execute(f"DROP DATABASE {name} WITH (FORCE)")
    await connection.close()


@pytest.fixture(scope="session")
async def owner_url(empty_database: URL) -> URL:
    """The migrated database, seen by its owner."""
    async with role_lock() as admin:
        await migrate(empty_database, "head")
        await admin.execute(f"ALTER ROLE exchange_app LOGIN PASSWORD '{APP_PASSWORD}'")
    return empty_database


@pytest.fixture(scope="session")
async def app_url(owner_url: URL) -> URL:
    """The same database, seen by the application's user with its limited rights."""
    return owner_url.set(username="exchange_app", password=APP_PASSWORD)


@pytest.fixture(scope="session")
async def app_engine(app_url: URL) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(app_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def owner(owner_url: URL) -> AsyncIterator[asyncpg.Connection]:
    connection = await asyncpg.connect(plain(owner_url))
    yield connection
    await connection.close()


@pytest.fixture
async def storage(app_engine: AsyncEngine, owner: asyncpg.Connection) -> SqlStorage:
    """An empty database, except for the instrument."""
    tables = ", ".join(name for name in Base.metadata.tables if name != "instruments")
    await owner.execute(f"TRUNCATE {tables}")
    return SqlStorage(app_engine, new_id)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()
