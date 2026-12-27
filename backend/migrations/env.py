"""Runs migrations as the owner of the database, never as the application's user."""

import asyncio
import os

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from exchange.adapters.db.models import Base


def run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=Base.metadata, compare_server_default=False
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_with_own_connection() -> None:
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"], poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(run)
        await connection.commit()
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

given: Connection | None = context.config.attributes.get("connection")
if given is None:
    asyncio.run(run_with_own_connection())
else:
    run(given)
