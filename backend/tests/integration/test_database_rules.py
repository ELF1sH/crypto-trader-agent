"""docs/data-model.md, section 4: rules that hold even if the code is wrong."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest
from sqlalchemy import URL

from exchange.adapters.db.storage import SqlStorage
from tests.conftest import plain
from tests.unit.builders import NOW

ACCOUNT, ORDER, POSITION, TRADE = (UUID(int=n) for n in range(1, 5))
ROWS: dict[str, dict[str, Any]] = {
    "accounts": {
        "id": ACCOUNT, "name": "a", "status": "active", "starting_balance": 100, "balance": 100,
        "created_at": NOW, "updated_at": NOW,
    },
    "positions": {
        "id": POSITION, "account_id": ACCOUNT, "instrument_id": 1, "side": "long",
        "status": "open", "quantity": 1, "entry_price": 100, "leverage": 20, "margin": 5,
        "liquidation_price": 95, "realized_pnl": 0, "opened_at": NOW, "closed_at": None,
    },
    "orders": {
        "id": ORDER, "account_id": ACCOUNT, "instrument_id": 1, "position_id": POSITION,
        "client_order_id": "one", "position_side": "long", "action": "open", "type": "market",
        "status": "filled", "quantity": 1, "leverage": 20, "filled_quantity": 1,
        "limit_price": None, "trigger_price": None, "reserved_margin": 0, "created_at": NOW,
        "updated_at": NOW,
    },
    "trades": {
        "id": TRADE, "order_id": ORDER, "position_id": POSITION, "price": 100, "quantity": 1,
        "liquidity": "taker", "fee": 1, "realized_pnl": 0, "is_recovered": False,
        "executed_at": NOW,
    },
    "ledger_entries": {
        "account_id": ACCOUNT, "position_id": POSITION, "type": "funding", "amount": -1,
        "balance_after": 99, "funding_time": NOW, "created_at": NOW,
    },
    "candles_1m": {
        "instrument_id": 1, "open_time": NOW, "open": 1, "high": 1, "low": 1, "close": 1,
        "volume": 1, "quote_volume": 1, "trade_count": 1, "taker_buy_volume": 1,
        "taker_buy_quote_volume": 1,
    },
    "fear_greed": {"date": NOW.date(), "value": 10, "classification": "Extreme Fear"},
}  # fmt: skip


async def add(connection: asyncpg.Connection, table: str, **changed: Any) -> None:
    row = ROWS[table] | changed
    places = ", ".join(f"${number}" for number in range(1, len(row) + 1))
    await connection.execute(
        f"INSERT INTO {table} ({', '.join(row)}) VALUES ({places})", *row.values()
    )


@pytest.fixture
async def app(storage: SqlStorage, app_url: URL) -> AsyncIterator[asyncpg.Connection]:
    connection = await asyncpg.connect(plain(app_url))
    for table in ROWS:
        await add(connection, table)
    yield connection
    await connection.close()


@pytest.mark.parametrize(
    ("table", "changed"),
    [
        ("positions", {"id": uuid4()}),
        ("orders", {"id": uuid4()}),
        ("ledger_entries", {}),
        ("candles_1m", {}),
        ("accounts", {"id": uuid4()}),
    ],
    ids=["second open long", "client_order_id", "second funding", "market data", "account name"],
)
async def test_duplicates_are_refused(
    app: asyncpg.Connection, table: str, changed: dict[str, Any]
) -> None:
    with pytest.raises(asyncpg.UniqueViolationError):
        await add(app, table, **changed)


async def test_what_is_not_a_duplicate_is_allowed(app: asyncpg.Connection) -> None:
    await add(app, "positions", id=uuid4(), side="short")
    await add(app, "positions", id=uuid4(), status="closed", quantity=0, closed_at=NOW)
    await add(app, "orders", id=uuid4(), client_order_id=None)
    await add(app, "orders", id=uuid4(), client_order_id=None)
    await add(app, "ledger_entries", type="fee", funding_time=None)
    await add(app, "ledger_entries", type="fee", funding_time=None)


@pytest.mark.parametrize(
    ("table", "changed"),
    [
        ("accounts", {"balance": -1}),
        ("accounts", {"starting_balance": 0}),
        ("positions", {"side": "short", "quantity": 0}),
        ("positions", {"side": "short", "quantity": -1}),
        ("positions", {"side": "short", "entry_price": 0}),
        ("positions", {"side": "short", "margin": -1}),
        ("positions", {"side": "short", "leverage": 21}),
        ("positions", {"side": "short", "leverage": 0.5}),
        ("positions", {"side": "short", "closed_at": NOW}),
        ("orders", {"quantity": 0}),
        ("orders", {"filled_quantity": 2}),
        ("orders", {"reserved_margin": -1}),
        ("orders", {"type": "limit"}),
        ("orders", {"type": "limit", "limit_price": 0}),
        ("orders", {"limit_price": 5}),
        ("orders", {"type": "stop_loss"}),
        ("orders", {"trigger_price": 5}),
        ("orders", {"leverage": 0}),
        ("orders", {"leverage": 21}),
        ("orders", {"leverage": None}),
        ("orders", {"action": "close"}),
        ("trades", {"price": 0}),
        ("trades", {"quantity": 0}),
        ("trades", {"fee": -1}),
        ("ledger_entries", {"balance_after": -1, "type": "fee", "funding_time": None}),
        ("ledger_entries", {"funding_time": None}),
        ("candles_1m", {"low": 2}),
        ("fear_greed", {"value": 101}),
    ],
    ids=str,
)
async def test_impossible_values_are_refused(
    app: asyncpg.Connection, table: str, changed: dict[str, Any]
) -> None:
    fresh = {"id": uuid4()} if "id" in ROWS[table] else {}
    unique = {"client_order_id": None} if table == "orders" else {}
    with pytest.raises(asyncpg.CheckViolationError):
        await add(app, table, **(fresh | unique | changed))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE trades SET price = 1",
        "DELETE FROM trades",
        "UPDATE ledger_entries SET amount = 1",
        "DELETE FROM ledger_entries",
        "DELETE FROM accounts",
        "DELETE FROM orders",
        "DELETE FROM positions",
        "UPDATE instruments SET taker_fee_rate = 0",
        "UPDATE candles_1m SET close = 1",
        "DROP TABLE accounts",
        "TRUNCATE trades",
    ],
)
async def test_the_application_cannot_change_history(
    app: asyncpg.Connection, statement: str
) -> None:
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app.execute(statement)
