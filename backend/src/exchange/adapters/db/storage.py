"""Transactions on Postgres."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from exchange.adapters.db.accounts import SqlAccountRepository
from exchange.adapters.db.market import SqlMarketRepository
from exchange.adapters.db.trading import SqlTradingRepository
from exchange.services.events import Event, encode
from exchange.services.ports import IdFactory, Transaction


class SqlEventPublisher:
    """Postgres delivers these notifications only when the transaction commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def publish(self, event: Event) -> None:
        channel, payload = encode(event)
        await self._session.execute(select(func.pg_notify(channel.value, payload)))


class SqlTransaction:
    def __init__(self, session: AsyncSession, new_id: IdFactory) -> None:
        self.accounts = SqlAccountRepository(session)
        self.trading = SqlTradingRepository(session, new_id)
        self.market = SqlMarketRepository(session)
        self.events = SqlEventPublisher(session)


class SqlStorage:
    def __init__(self, engine: AsyncEngine, new_id: IdFactory) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._new_id = new_id

    def begin(self) -> AbstractAsyncContextManager[Transaction]:
        return self._begin()

    def read(self) -> AbstractAsyncContextManager[Transaction]:
        return self._read()

    @asynccontextmanager
    async def _begin(self) -> AsyncIterator[Transaction]:
        async with self._sessions() as session, session.begin():
            yield SqlTransaction(session, self._new_id)

    @asynccontextmanager
    async def _read(self) -> AsyncIterator[Transaction]:
        async with self._sessions() as session:
            await session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": True,
                }
            )
            yield SqlTransaction(session, self._new_id)
