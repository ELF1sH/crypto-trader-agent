"""One account can never reach another account's data. New endpoints are covered by themselves."""

from typing import Any
from uuid import uuid4

import httpx
import pytest

from tests.api.conftest import Exchange

BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("put", "/leverage"): {"leverage": 5},
    ("post", "/orders"): {
        "position_side": "long", "action": "open", "type": "market", "quantity": "0.1",
    },
    ("patch", ""): {"name": "stolen"},
    ("post", "/api-keys"): {"name": "stolen"},
}  # fmt: skip
PUBLIC = {"/api/v1/health"}


async def endpoints(exchange: Exchange) -> list[tuple[str, str, dict[str, Any]]]:
    """Method, path and description of every endpoint, taken from the running API."""
    root = exchange.url.removesuffix("/api/v1")
    async with httpx.AsyncClient() as client:
        schema = (await client.get(f"{root}/openapi.json")).json()
    return [
        (method, path, operation)
        for path, operations in schema["paths"].items()
        for method, operation in operations.items()
    ]


async def test_another_account_looks_like_one_that_does_not_exist(exchange: Exchange) -> None:
    victim, victim_key = await exchange.account()
    _, attacker_key = await exchange.account()
    async with exchange.client(victim_key) as owner:
        body = BODIES["post", "/orders"] | {"type": "limit", "limit_price": "90000"}
        order_id = (await owner.post(f"/accounts/{victim}/orders", json=body)).json()["id"]
        await exchange.kit.settle()
        before = (await owner.get(f"/accounts/{victim}")).json()

        checked = 0
        async with exchange.client(attacker_key) as attacker:
            for method, path, operation in await endpoints(exchange):
                if "{account_id}" not in path:
                    continue
                suffix = path.split("{account_id}")[1]
                real, missing = (
                    path.removeprefix("/api/v1")
                    .replace("{account_id}", str(account))
                    .replace("{order_id}", order_id)
                    .replace("{key_id}", str(uuid4()))
                    for account in (victim, uuid4())
                )
                found_body = BODIES.get((method, suffix))
                answers = [
                    await attacker.request(method.upper(), found, json=found_body)
                    for found in (real, missing)
                ]
                expected = 403 if operation["tags"] == ["Admin"] else 404
                assert [a.status_code for a in answers] == [expected] * 2, f"{method} {path}"
                assert answers[0].content == answers[1].content
                checked += 1
        assert checked >= 18
        assert (await owner.get(f"/accounts/{victim}")).json() == before
        orders = (await owner.get(f"/accounts/{victim}/orders")).json()["items"]
        assert [(order["id"], order["status"]) for order in orders] == [(order_id, "open")]


async def test_an_order_id_of_another_account_does_not_help(exchange: Exchange) -> None:
    victim, victim_key = await exchange.account()
    attacker_id, attacker_key = await exchange.account()
    async with exchange.client(victim_key) as owner, exchange.client(attacker_key) as attacker:
        body = BODIES["post", "/orders"] | {"type": "limit", "limit_price": "90000"}
        order = (await owner.post(f"/accounts/{victim}/orders", json=body)).json()["id"]
        path = f"/accounts/{attacker_id}/orders/{order}"
        assert (await attacker.get(path)).status_code == 404
        assert (await attacker.delete(path)).status_code == 404


@pytest.mark.parametrize("key", ["", "wrong", "ex_0123456789abcdef_" + "a" * 43])
async def test_every_endpoint_needs_a_valid_key(exchange: Exchange, key: str) -> None:
    async with exchange.client(key) as client:
        for method, path, operation in await endpoints(exchange):
            if path in PUBLIC:
                assert "security" not in operation
                continue
            assert operation["security"] == [{"APIKeyHeader": []}], path
            address = path.removeprefix("/api/v1")
            for name in ("account_id", "order_id", "key_id"):
                address = address.replace(f"{{{name}}}", str(uuid4()))
            answer = await client.request(method.upper(), address)
            assert (answer.status_code, answer.json()["error"]["code"]) == (
                401,
                "invalid_api_key",
            ), f"{method} {path}"


async def test_an_account_key_cannot_use_admin_endpoints(exchange: Exchange) -> None:
    account, key = await exchange.account()
    async with exchange.client(key) as client:
        for method, path in (
            ("GET", "/accounts"),
            ("POST", "/accounts"),
            ("POST", f"/accounts/{account}/reset"),
            ("POST", f"/accounts/{account}/close"),
            ("GET", "/system/data-health"),
        ):
            answer = await client.request(method, path, json={"name": "x"})
            assert answer.json()["error"]["code"] == "admin_required"
        assert (await client.get("/me")).json() == {"role": "account", "account_id": str(account)}
    assert (await exchange.admin.get("/me")).json() == {"role": "admin", "account_id": None}


async def test_only_a_hash_of_the_key_is_saved(exchange: Exchange) -> None:
    account, key = await exchange.account()
    secret = key.rsplit("_", 1)[1] if key.count("_") == 2 else key[20:]
    row = await exchange.kit.owner.fetchrow("SELECT * FROM api_keys")
    assert row is not None
    assert not any(secret in str(value) for value in row.values())
    listed = await exchange.admin.get(f"/accounts/{account}/api-keys")
    assert secret not in listed.text
    assert key.startswith(listed.json()[0]["prefix"])


async def test_a_revoked_key_stops_working(exchange: Exchange) -> None:
    account, key = await exchange.account()
    path = f"/accounts/{account}/api-keys"
    key_id = (await exchange.admin.get(path)).json()[0]["id"]
    async with exchange.client(key) as client:
        assert (await client.get("/me")).status_code == 200
        assert (await exchange.admin.delete(f"{path}/{key_id}")).status_code == 204
        assert (await client.get("/me")).status_code == 401
    listed = (await exchange.admin.get(path)).json()[0]
    assert listed["revoked_at"] is not None
    assert listed["last_used_at"] is not None


async def test_the_websocket_refuses_other_accounts_and_wrong_keys(exchange: Exchange) -> None:
    victim, _ = await exchange.account()
    _, attacker_key = await exchange.account()
    async with exchange.socket(attacker_key) as socket:
        for account in (victim, uuid4()):
            await socket.subscribe(f"account:{account}")
            message = await socket.read()
            assert (message["type"], message["data"]["code"]) == ("error", "not_found")
    async with exchange.socket("wrong") as socket:
        await socket.connection.wait_closed()
        assert socket.connection.close_code == 1008
