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


async def test_leverage_moves_from_accounts_to_orders_and_back() -> None:
    name = f"test_{secrets.token_hex(6)}"
    admin = await asyncpg.connect(plain(ADMIN_URL))
    await admin.execute(f"CREATE DATABASE {name}")
    try:
        url = ADMIN_URL.set(database=name)
        async with role_lock():
            await migrate(url, "0001")
        connection = await asyncpg.connect(plain(url))
        # The position was opened at 20x. The account changed to 5x later, when it was empty.
        await connection.execute("""
            INSERT INTO accounts (id, name, status, leverage, starting_balance, balance,
                created_at, updated_at)
            VALUES (lpad('1', 32, '0')::uuid, 'used', 'active', 5, 100, 100, now(), now()),
                   (lpad('2', 32, '0')::uuid, 'new', 'active', 5, 100, 100, now(), now());
            INSERT INTO positions (id, account_id, instrument_id, side, status, quantity,
                entry_price, leverage, margin, liquidation_price, realized_pnl, opened_at,
                closed_at)
            VALUES (lpad('3', 32, '0')::uuid, lpad('1', 32, '0')::uuid, 1, 'long', 'closed', 0,
                100, 20, 0, 0, 0, now(), now());
            INSERT INTO orders (id, account_id, instrument_id, position_id, position_side, action,
                type, status, quantity, filled_quantity, limit_price, reserved_margin, created_at,
                updated_at)
            SELECT lpad(n::text, 32, '0')::uuid, lpad('1', 32, '0')::uuid, 1, position, 'long',
                action::order_action, type::order_type, status::order_status, 1, filled, price, 0,
                now() + n * interval '1 second', now()
            FROM (VALUES
                (4, lpad('3', 32, '0')::uuid, 'open', 'market', 'filled', 1, NULL::numeric),
                (5, lpad('3', 32, '0')::uuid, 'close', 'market', 'filled', 1, NULL),
                (6, NULL, 'open', 'limit', 'open', 0, 90)
            ) AS found (n, position, action, type, status, filled, price);
        """)
        orders = "SELECT leverage FROM orders ORDER BY created_at"
        async with role_lock():
            await migrate(url, "head")
        assert [row["leverage"] for row in await connection.fetch(orders)] == [20, None, 5]
        assert await connection.fetchval("SELECT leverage FROM positions") == 20
        async with role_lock():
            await migrate(url, "0001", down=True)
        accounts = await connection.fetch("SELECT leverage FROM accounts ORDER BY name")
        assert [row["leverage"] for row in accounts] == [20, 5]
        await connection.close()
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
