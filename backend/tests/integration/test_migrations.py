import secrets

import asyncpg
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import URL, Connection
from sqlalchemy.ext.asyncio import create_async_engine

from exchange.adapters.db.models import Base
from tests.conftest import ADMIN_URL, migrate, plain, role_lock


async def test_migrations_run_up_and_down_and_leave_nothing() -> None:
    name = f"test_{secrets.token_hex(6)}"
    admin = await asyncpg.connect(plain(ADMIN_URL))
    await admin.execute(f"CREATE DATABASE {name}")
    try:
        url = ADMIN_URL.set(database=name)
        async with role_lock():
            await migrate(url, "head")
            await migrate(url, "base", down=True)
        connection = await asyncpg.connect(plain(url))
        tables = await connection.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        enums = await connection.fetchval("SELECT count(*) FROM pg_type WHERE typtype = 'e'")
        await connection.close()
        assert [row["tablename"] for row in tables] == ["alembic_version"]
        assert enums == 0
        async with role_lock():
            await migrate(url, "head")
    finally:
        await admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        await admin.close()


async def test_migrated_database_matches_the_models(owner_url: URL) -> None:
    def difference(connection: Connection) -> object:
        return compare_metadata(MigrationContext.configure(connection), Base.metadata)

    engine = create_async_engine(owner_url)
    async with engine.connect() as connection:
        assert await connection.run_sync(difference) == []
    await engine.dispose()
    assert len(Base.metadata.tables) == 15
