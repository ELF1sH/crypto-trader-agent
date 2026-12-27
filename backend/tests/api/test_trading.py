from decimal import Decimal as D
from typing import Any

import pytest

from exchange.services.events import EngineStatus
from tests.api.conftest import Exchange

CLOSE = {"position_side": "long", "action": "close", "type": "market", "quantity": "0.1"}
MARKET = CLOSE | {"action": "open", "leverage": 20}


async def test_the_whole_way_of_an_order(exchange: Exchange) -> None:
    account, key = await exchange.account()
    async with exchange.client(key) as client, exchange.socket(key) as socket:
        await socket.subscribe(f"account:{account}")
        snapshot = await socket.wait_for("snapshot")
        assert snapshot["data"]["account"]["free_balance"] == "10000"
        assert snapshot["data"]["orders"] == snapshot["data"]["positions"] == []

        placed = await client.post(f"/accounts/{account}/orders", json=MARKET)
        assert (placed.status_code, placed.json()["status"]) == (202, "pending")

        trade = (await socket.wait_for("trade_created"))["data"]
        assert (trade["price"], trade["quantity"], trade["fee"]) == ("100000", "0.1", "5")
        assert (trade["position_side"], trade["action"]) == ("long", "open")
        assert trade["order_type"] == "market"
        position = (await socket.wait_for("position_updated"))["data"]
        assert (position["liquidation_price"], position["margin"]) == ("95381.6", "500")
        assert (placed.json()["leverage"], position["leverage"]) == (20, "20")
        balance = (await socket.wait_for("balance_updated"))["data"]
        assert (balance["balance"], balance["free_balance"]) == ("9995", "9495")

        order = (await client.get(f"/accounts/{account}/orders/{placed.json()['id']}")).json()
        assert (order["status"], len(order["trades"])) == ("filled", 1)

        await exchange.price("101000")
        state = (await client.get(f"/accounts/{account}")).json()
        assert (state["unrealized_pnl"], state["equity"]) == ("100", "10095")

        await client.post(f"/accounts/{account}/orders", json=CLOSE)
        await exchange.kit.settle()
        stats = (await client.get(f"/accounts/{account}/stats")).json()
        # Opening fee 5, profit 100, closing fee 5.05.
        assert stats["equity"] == "10089.95"
        assert (stats["realized_pnl"], stats["fees"], stats["win_rate"]) == ("100", "10.05", "1")
        assert stats["total_return"] == "0.008995"
        ledger = (await client.get(f"/accounts/{account}/ledger")).json()["items"]
        assert [entry["type"] for entry in ledger] == ["fee", "realized_pnl", "fee", "deposit"]
        assert sum(D(entry["amount"]) for entry in ledger) == D("10089.95")


async def test_equity_over_time_in_longer_steps(exchange: Exchange) -> None:
    account, key = await exchange.account()
    # From 00:50 to 02:05, every 5 minutes. The balance tells the rows apart.
    await exchange.kit.owner.execute(
        """
        INSERT INTO equity_snapshots (account_id, time, balance, unrealized_pnl, equity)
        SELECT $1, '2026-01-01T00:50Z'::timestamptz + n * interval '5 minutes', n, 0, n
        FROM generate_series(0, 15) AS n
        """,
        account,
    )
    async with exchange.client(key) as client:

        async def balances(**query: Any) -> list[str]:
            answer = await client.get(f"/accounts/{account}/equity", params=query)
            assert answer.status_code == 200, answer.text
            return [row["balance"] for row in answer.json()["items"]]

        assert await balances() == [str(n) for n in range(16)]
        assert await balances(interval="1h") == ["1", "13", "15"]
        assert await balances(interval="1d") == ["15"]
        assert await balances(interval="1h", limit=2) == ["13", "15"]

        query: dict[str, Any] = {"interval": "1h", "start": "2026-01-01T00:00Z", "limit": 2}
        first = (await client.get(f"/accounts/{account}/equity", params=query)).json()
        assert [row["balance"] for row in first["items"]] == ["1", "13"]
        assert await balances(**query, cursor=first["next_cursor"]) == ["15"]
        wrong = await client.get(f"/accounts/{account}/equity", params={"interval": "2h"})
        assert wrong.status_code == 422


async def test_a_repeated_client_order_id_returns_the_first_order(exchange: Exchange) -> None:
    account, key = await exchange.account()
    order = MARKET | {"client_order_id": "my-order-42"}
    async with exchange.client(key) as client:
        first = await client.post(f"/accounts/{account}/orders", json=order)
        await exchange.kit.pass_time(11, None)
        # Prices are stale by now, and still the retry is safe.
        again = await client.post(f"/accounts/{account}/orders", json=order)
        assert (first.status_code, again.status_code) == (202, 200)
        assert first.json()["id"] == again.json()["id"]
        listed = (await client.get(f"/accounts/{account}/orders")).json()["items"]
        assert len(listed) == 1


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"quantity": "0.0001"}, "quantity"),
        ({"quantity": "0"}, "quantity"),
        ({"quantity": "-1"}, "quantity"),
        ({"quantity": 0.1}, "quantity"),
        ({"quantity": "NaN"}, "quantity"),
        ({"quantity": "0.0004"}, "quantity"),
        ({"type": "limit"}, "limit_price"),
        ({"limit_price": "100000"}, "limit_price"),
        ({"type": "limit", "limit_price": "100000.05"}, "limit_price"),
        ({"type": "stop_loss", "trigger_price": "90000"}, "action"),
        ({"type": "stop_loss", "action": "close"}, "trigger_price"),
        ({"leverage": None}, "leverage"),
        ({"leverage": 0}, "leverage"),
        ({"leverage": 21}, "leverage"),
        ({"leverage": "2.5"}, "leverage"),
        ({"action": "close"}, "leverage"),
        ({"type": "liquidation"}, "type"),
        ({"symbol": "ETHUSDT"}, "symbol"),
        ({"surprise": 1}, "surprise"),
        ({"type": "limit", "limit_price": "100", "quantity": "0.001"}, "quantity"),
    ],
    ids=str,
)
async def test_quick_checks(exchange: Exchange, change: dict[str, Any], field: str) -> None:
    account, key = await exchange.account()
    async with exchange.client(key) as client:
        answer = await client.post(f"/accounts/{account}/orders", json=MARKET | change)
        assert answer.status_code == 422, answer.text
        error = answer.json()["error"]
        assert error["code"] == "invalid_request"
        named = [error["details"].get("field")] + [
            problem["field"].split(".")[0] for problem in error["details"].get("problems", [])
        ]
        assert field in named
        assert (await client.get(f"/accounts/{account}/orders")).json()["items"] == []


async def test_cancelling(exchange: Exchange) -> None:
    account, key = await exchange.account()
    path = f"/accounts/{account}/orders"
    limit = MARKET | {"type": "limit", "limit_price": "90000"}
    async with exchange.client(key) as client:
        ids = [(await client.post(path, json=limit)).json()["id"] for _ in range(3)]
        await exchange.kit.settle()
        assert (await client.get(f"/accounts/{account}")).json()["reserved_margin"] == "1355.4"
        cancelled = await client.delete(f"{path}/{ids[0]}")
        assert cancelled.json()["status"] == "cancelled"
        again = await client.delete(f"{path}/{ids[0]}")
        assert (again.status_code, again.json()["error"]["code"]) == (409, "order_already_final")
        assert {order["id"] for order in (await client.delete(path)).json()} == set(ids[1:])
        assert (await client.get(f"/accounts/{account}")).json()["free_balance"] == "10000"


async def test_new_orders_are_refused_while_prices_are_stale(exchange: Exchange) -> None:
    account, key = await exchange.account()
    path = f"/accounts/{account}/orders"
    async with exchange.client(key) as client:
        limit = MARKET | {"type": "limit", "limit_price": "90000"}
        waiting = (await client.post(path, json=limit)).json()["id"]
        await exchange.kit.settle()
        await exchange.kit.pass_time(11, None)
        refused = await client.post(path, json=MARKET)
        assert (refused.status_code, refused.json()["error"]["code"]) == (503, "prices_stale")
        assert (await client.get("/system/status")).json()["status"] == "stale"
        assert (await client.delete(f"{path}/{waiting}")).status_code == 200


async def test_new_orders_are_refused_during_recovery(exchange: Exchange) -> None:
    account, key = await exchange.account()
    await exchange.kit.status.change(EngineStatus.RECOVERING)
    await exchange.kit.settle()
    async with exchange.client(key) as client:
        refused = await client.post(f"/accounts/{account}/orders", json=MARKET)
        assert refused.status_code == 503
        assert "recovering" in refused.json()["error"]["message"]


async def test_rejections_say_why(exchange: Exchange) -> None:
    account, key = await exchange.account(starting_balance="100")
    async with exchange.client(key) as client:
        for body, reason in ((MARKET, "insufficient_balance"), (CLOSE, "no_open_position")):
            placed = await client.post(f"/accounts/{account}/orders", json=body)
            await exchange.kit.settle()
            path = f"/accounts/{account}/orders/{placed.json()['id']}"
            order = (await client.get(path)).json()
            assert (order["status"], order["reject_reason"]) == ("rejected", reason)


async def test_leverage_is_chosen_for_each_order(exchange: Exchange) -> None:
    account, key = await exchange.account()
    path = f"/accounts/{account}"
    async with exchange.client(key) as client:
        for leverage in (5, 20):
            await client.post(f"{path}/orders", json=MARKET | {"leverage": leverage})
        await client.post(f"{path}/orders", json=MARKET | {"leverage": 2, "position_side": "short"})
        await exchange.kit.settle()
        positions = (await client.get(f"{path}/positions")).json()["items"]
        assert {(p["side"], p["leverage"], p["margin"]) for p in positions} == {
            ("long", "8", "2500"),
            ("short", "2", "5000"),
        }
        await client.post(f"{path}/orders", json=CLOSE)
        orders = (await client.get(f"{path}/orders")).json()["items"]
        assert [order["leverage"] for order in orders] == [None, 2, 20, 5]


async def test_an_account_has_no_leverage(exchange: Exchange) -> None:
    account, _ = await exchange.account()
    path = f"/accounts/{account}"
    assert "leverage" not in (await exchange.admin.get(path)).json()
    assert (await exchange.admin.put(f"{path}/leverage", json={"leverage": 5})).status_code == 404
    refused = await exchange.admin.post("/accounts", json={"name": "x", "leverage": 5})
    assert refused.status_code == 422


async def test_lists_are_read_in_pages(exchange: Exchange) -> None:
    account, key = await exchange.account()
    async with exchange.client(key) as client:
        for number in range(5):
            body = MARKET | {"quantity": "0.01", "client_order_id": str(number)}
            await client.post(f"/accounts/{account}/orders", json=body)
        await exchange.kit.settle()
        for name, count in (("orders", 5), ("trades", 5), ("ledger", 6)):
            seen, cursor = [], None
            for _ in range(10):
                params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
                page = (await client.get(f"/accounts/{account}/{name}", params=params)).json()
                seen += [row["id"] for row in page["items"]]
                cursor = page["next_cursor"]
                if cursor is None:
                    break
            assert len(seen) == len(set(seen)) == count, name
        wrong = await client.get(f"/accounts/{account}/orders", params={"cursor": "nonsense"})
        assert wrong.status_code == 422
        found = await client.get(f"/accounts/{account}/orders", params={"status": "open"})
        assert found.json()["items"] == []


async def test_managing_accounts(exchange: Exchange) -> None:
    admin = exchange.admin
    account, key = await exchange.account(starting_balance="5000")
    path = f"/accounts/{account}"
    async with exchange.client(key) as client:
        name = (await client.get(path)).json()["name"]
        await client.post(f"{path}/orders", json=MARKET | {"quantity": "0.01"})
        await exchange.kit.settle()
        for action in ("reset", "close"):
            refused = await admin.post(f"{path}/{action}")
            assert refused.json()["error"]["code"] == "account_not_empty"
        await client.post(f"{path}/orders", json=CLOSE | {"quantity": "0.01"})
        await exchange.kit.settle()

        assert (await client.get(path)).json()["balance"] == "4999"
        exchange.kit.clock.advance(seconds=1)
        reset = (await admin.post(f"{path}/reset")).json()
        assert (reset["balance"], reset["total_return"]) == ("5000", "0")
        ledger = (await client.get(f"{path}/ledger")).json()["items"]
        assert (ledger[0]["type"], ledger[0]["amount"], len(ledger)) == ("reset", "1", 5)
        stats = (await client.get(f"{path}/stats")).json()
        assert (stats["finished_positions"], stats["fees"], stats["win_rate"]) == (0, "0", None)

        other, _ = await exchange.account()
        taken = await admin.patch(f"/accounts/{other}", json={"name": name})
        assert taken.json()["error"]["code"] == "name_taken"
        renamed = await admin.patch(path, json={"name": "renamed"})
        assert renamed.json()["name"] == "renamed"

        assert (await admin.post(f"{path}/close")).json()["status"] == "closed"
        assert (await client.get(path)).status_code == 401
        order = await admin.post(f"{path}/orders", json=MARKET)
        assert order.json()["error"]["code"] == "account_closed"
        assert len((await admin.get(f"{path}/ledger")).json()["items"]) == 5
    listed = (await admin.get("/accounts")).json()
    assert [row["status"] for row in listed] == ["closed", "active"]
