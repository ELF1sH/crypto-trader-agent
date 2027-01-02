"""An engine with a scripted market, a controlled clock and a real database."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal as D
from uuid import UUID

import asyncpg

from exchange.adapters.db.storage import SqlStorage
from exchange.domain.entities import Order
from exchange.domain.market import BookLevel, OrderBook
from exchange.domain.types import OrderAction, OrderType, PositionSide
from exchange.engine.market_state import MarketState
from exchange.engine.status import StatusReporter
from exchange.engine.trading_loop import TradingLoop
from exchange.services.accounts import AccountService
from exchange.services.events import EngineStatus, OrderCancelled, OrderCreated
from exchange.services.live import LiveMarket
from exchange.services.market_data import MarketDataService
from exchange.services.orders import OrderService
from exchange.services.ports import BookUpdate, LastPriceUpdate, MarkPriceUpdate
from exchange.services.trading import TradingService
from tests.fakes import FakeClock, FakeFearGreedSource, FakeMarketSource
from tests.unit.builders import BTC, new_id

ADMIN_KEY = "test-admin-key-that-is-long-enough-000"


@dataclass
class EngineKit:
    storage: SqlStorage
    clock: FakeClock
    source: FakeMarketSource
    owner: asyncpg.Connection
    market: MarketState
    status: StatusReporter
    trading: TradingService
    market_data: MarketDataService
    loop: TradingLoop
    live: LiveMarket
    accounts: AccountService
    orders: OrderService

    @classmethod
    def build(cls, storage: SqlStorage, clock: FakeClock, owner: asyncpg.Connection) -> EngineKit:
        source = FakeMarketSource(clock)
        source.price = D(100000)
        live = LiveMarket(clock)
        market = MarketState(clock)
        status = StatusReporter(storage, market, BTC.id)
        market_data = MarketDataService(storage, source, FakeFearGreedSource(), clock, BTC)
        trading = TradingService(storage, clock, BTC)
        return cls(
            storage=storage,
            clock=clock,
            source=source,
            owner=owner,
            market=market,
            status=status,
            trading=trading,
            market_data=market_data,
            loop=TradingLoop(
                market, status, trading, market_data, clock, lambda: None, retry_seconds=0.02
            ),
            live=live,
            accounts=AccountService(storage, clock, new_id, live, BTC.id, ADMIN_KEY),
            orders=OrderService(storage, clock, new_id, live),
        )

    def restarted(self) -> EngineKit:
        """A new engine process with empty memory, on the same database and market."""
        fresh = EngineKit.build(self.storage, self.clock, self.owner)
        fresh.loop._market_data._source = self.source
        fresh.source = self.source
        return fresh

    # --- Market ----------------------------------------------------------------------------

    def price(self, price: str, mark: str | None = None, depth: str = "1000") -> None:
        """New last price, mark price and book, at the current time."""
        now = self.clock.now()
        level = (BookLevel(D(price), D(depth)),)
        funding = now.replace(hour=16, minute=0, second=0, microsecond=0)
        self.market.apply(LastPriceUpdate(D(price), now))
        self.market.apply(MarkPriceUpdate(D(mark or price), now, funding))
        self.market.apply(BookUpdate(OrderBook(level, level), now))

    async def pass_time(self, seconds: int, price: str | None) -> None:
        """Second by second. Without a price, the feed is silent."""
        for _ in range(seconds):
            self.clock.advance(seconds=1)
            if price is not None:
                self.price(price)
        await self.settle()

    async def settle(self) -> None:
        """Give the loop time to handle everything it has seen."""
        self.market.changed.set()
        await asyncio.sleep(0.12)

    @asynccontextmanager
    async def running(self, price: str | None = "100000") -> AsyncIterator[None]:
        if price is not None:
            self.price(price)
        task = asyncio.create_task(self.loop.run())
        try:
            if price is not None:
                await self.until(EngineStatus.LIVE)
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def until(self, status: EngineStatus) -> None:
        async with asyncio.timeout(5):
            while self.status.status is not status:  # noqa: ASYNC110 - nothing to wait on
                await asyncio.sleep(0.01)

    # --- Accounts --------------------------------------------------------------------------

    async def account(self, balance: str = "10000") -> UUID:
        name = f"account {new_id()}"
        return (await self.accounts.create(name, D(balance))).id

    async def order(
        self,
        account_id: UUID,
        kind: str,
        quantity: str = "0.1",
        *,
        side: str = "long",
        action: str = "open",
        limit: str | None = None,
        trigger: str | None = None,
        leverage: int = 20,
        announce: bool = True,
    ) -> UUID:
        """Saves an order as the API would."""
        now = self.clock.now()
        order = Order(
            id=new_id(),
            account_id=account_id,
            instrument_id=BTC.id,
            position_side=PositionSide(side),
            action=OrderAction(action),
            type=OrderType(kind),
            quantity=D(quantity),
            leverage=leverage if action == "open" else None,
            limit_price=D(limit) if limit else None,
            trigger_price=D(trigger) if trigger else None,
            created_at=now,
            updated_at=now,
        )
        async with self.storage.begin() as tx:
            await tx.trading.add_order(order)
        if announce:
            await self.loop.on_event(OrderCreated(order.id))
            await self.settle()
        return order.id

    async def cancel(self, account_id: UUID, order_id: UUID) -> None:
        await self.orders.cancel(account_id, order_id)
        await self.loop.on_event(OrderCancelled(order_id, account_id))

    # --- Results ---------------------------------------------------------------------------

    async def order_status(self, order_id: UUID) -> str:
        row = await self.owner.fetchrow(
            "SELECT status, reject_reason FROM orders WHERE id = $1", order_id
        )
        assert row is not None
        return str(row["reject_reason"] or row["status"])

    async def balance(self, account_id: UUID) -> D:
        value = await self.owner.fetchval("SELECT balance FROM accounts WHERE id = $1", account_id)
        assert isinstance(value, D)
        return value

    async def trades(self) -> list[asyncpg.Record]:
        return await self.owner.fetch("SELECT * FROM trades ORDER BY executed_at, id")

    async def checkpoint(self) -> datetime:
        value = await self.owner.fetchval(
            "SELECT last_processed_at FROM engine_checkpoints WHERE task = 'trading'"
        )
        assert isinstance(value, datetime)
        return value


async def check_books(owner: asyncpg.Connection) -> None:
    """Rules that must hold after every test."""
    wrong_balance = await owner.fetch("""
        SELECT a.id, a.balance, sum(l.amount) FROM accounts a
        JOIN ledger_entries l ON l.account_id = a.id
        GROUP BY a.id HAVING a.balance <> sum(l.amount)
    """)
    assert wrong_balance == [], "the ledger does not add up to the balance"
    negative = await owner.fetch("""
        SELECT a.id FROM accounts a WHERE a.balance
            - coalesce((SELECT sum(margin) FROM positions p WHERE p.account_id = a.id), 0)
            - coalesce((SELECT sum(reserved_margin) FROM orders o WHERE o.account_id = a.id), 0) < 0
    """)
    assert negative == [], "a free balance is negative"
    unequal = await owner.fetch("""
        SELECT o.id FROM orders o LEFT JOIN trades t ON t.order_id = o.id
        GROUP BY o.id HAVING o.filled_quantity <> coalesce(sum(t.quantity), 0)
    """)
    assert unequal == [], "an order and its trades disagree"
    held = await owner.fetch("""
        SELECT p.id FROM positions p JOIN trades t ON t.position_id = p.id
        JOIN orders o ON o.id = t.order_id GROUP BY p.id HAVING p.quantity <>
            sum(CASE o.action WHEN 'open' THEN t.quantity ELSE -t.quantity END)
    """)
    assert held == [], "a position and its trades disagree"
    finished = await owner.fetch("""
        SELECT id FROM orders WHERE reserved_margin <> 0
        AND status NOT IN ('open', 'partially_filled')
    """)
    assert finished == [], "a finished order still reserves money"
    orphans = await owner.fetch("""
        SELECT o.id FROM orders o WHERE o.action = 'close' AND o.status IN ('open',
        'partially_filled') AND NOT EXISTS (SELECT FROM positions p WHERE p.status = 'open'
            AND p.account_id = o.account_id AND p.side = o.position_side)
    """)
    assert orphans == [], "a closing order waits without a position"
