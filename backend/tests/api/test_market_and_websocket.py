import asyncio
from datetime import timedelta
from decimal import Decimal as D

import httpx

from exchange.domain.candles import MINUTE, Candle
from exchange.services.ports import FundingRate, SeriesName
from tests.api.conftest import Exchange
from tests.api.test_access import endpoints
from tests.unit.builders import NOW


async def test_swagger_describes_everything(exchange: Exchange) -> None:
    root = exchange.url.removesuffix("/api/v1")
    async with httpx.AsyncClient() as client:
        assert "swagger" in (await client.get(f"{root}/docs")).text
    found = await endpoints(exchange)
    assert len(found) == 32
    for method, path, operation in found:
        assert operation["summary"], path
        assert operation["tags"], path
        if path != "/api/v1/health":
            assert "401" in operation["responses"], f"{method} {path}"


async def test_market_endpoints(exchange: Exchange) -> None:
    kit = exchange.kit
    start = NOW - timedelta(hours=30)
    await kit.market_data.fill(SeriesName.CANDLES, start, NOW - MINUTE)
    await kit.market_data.fill(SeriesName.MARK_CANDLES, start, NOW - MINUTE)
    async with kit.storage.begin() as tx:
        await tx.market.add_funding_rates(1, [FundingRate(NOW, D("0.0001"), None)])
    get = exchange.admin.get

    (instrument,) = (await get("/market/instruments")).json()
    assert (instrument["symbol"], instrument["taker_fee_rate"]) == ("BTCUSDT", "0.0005")
    ticker = (await get("/market/ticker")).json()
    assert (ticker["last_price"], ticker["is_stale"]) == ("100000", False)
    assert ticker["time"].endswith("Z")
    book = (await get("/market/order-book")).json()
    assert book["bids"] == [["100000", "1000"]]

    first = (await get("/market/candles", params={
        "interval": "1h", "start": start.isoformat(), "limit": 20})).json()  # fmt: skip
    rest = (await get("/market/candles", params={
        "interval": "1h", "cursor": first["next_cursor"], "limit": 20})).json()  # fmt: skip
    assert (len(first["items"]), len(rest["items"]), rest["next_cursor"]) == (20, 10, None)
    assert first["items"][0]["trade_count"] == 60
    mark = (await get("/market/candles", params={"price": "mark", "limit": 1})).json()
    assert mark["items"][0]["volume"] is None

    params: dict[str, str | int] = {"names": "sma_3,rsi_14", "interval": "1h", "limit": 5}
    found = (await get("/market/indicators", params=params)).json()
    assert found["values"]["sma_3"] == ["100000"] * 5
    assert len(found["times"]) == len(found["values"]["rsi_14"]) == 5
    wrong = await get("/market/indicators", params={"names": "vwap"})
    assert wrong.status_code == 422

    assert (await get("/market/funding-rates")).json()["items"][0]["rate"] == "0.0001"
    for path in ("metrics", "order-book-snapshots"):
        assert (await get(f"/market/{path}")).json() == {"items": [], "next_cursor": None}
    assert (await get("/market/fear-greed")).json() == []
    assert (await get("/market/candles", params={"symbol": "ETHUSDT"})).status_code == 404
    naive = await get("/market/candles", params={"start": "2026-01-01T00:00:00"})
    assert naive.status_code == 422

    health = (await get("/system/data-health")).json()
    rows = {row["name"]: row for row in health["data"]}
    assert rows["candles_1m"]["missing_last_day"] == 0
    assert rows["market_metrics_5m"]["missing_last_day"] == 288
    assert health["free_disk_bytes"] == 123
    async with httpx.AsyncClient(base_url=exchange.url) as client:
        assert (await client.get("/health")).json() == {"status": "ok"}


async def test_market_channels(exchange: Exchange) -> None:
    kit = exchange.kit
    _, key = await exchange.account()
    async with exchange.socket(key) as socket:
        await socket.subscribe("ticker", "order_book", "candles:1m", "candles:5m", "status")
        subscribed = await socket.read()
        assert subscribed["type"] == "subscribed"
        assert len(subscribed["data"]) == 5
        await exchange.price("100500")
        ticker = await socket.wait_for("ticker")
        assert (ticker["channel"], ticker["data"]["last_price"]) == ("ticker", "100500")

        price = D(100)
        for offset in (-1, 0):
            minute = NOW + offset * MINUTE
            await kit.market_data.save_candle(
                Candle(minute, price, price, price, price, D(1), D(1), 1, D(1), D(1))
            )
        # 11:59 also finishes the interval of 5 minutes. 12:00 does not.
        channels = [(await socket.wait_for("candle"))["channel"] for _ in range(3)]
        assert channels == ["candles:1m", "candles:5m", "candles:1m"]

        kit.clock.advance(seconds=11)
        status = await socket.wait_for("status")
        assert status["data"]["status"] == "stale"

        await socket.send(action="unsubscribe", channels=["ticker"])
        assert (await socket.wait_for("unsubscribed"))["data"] == ["ticker"]


async def test_bad_messages_get_an_error_and_nothing_else(exchange: Exchange) -> None:
    _, key = await exchange.account()
    async with exchange.socket(key) as socket:
        await socket.connection.send("not json")
        assert (await socket.read())["data"]["code"] == "invalid_request"
        for channel in ("nonsense", "candles:7m", "account:me", "account:"):
            await socket.subscribe(channel)
            assert (await socket.read())["data"]["code"] == "invalid_request"
        await socket.subscribe("status")
        assert (await socket.wait_for("snapshot"))["data"]["status"] == "live"


async def test_a_revoked_key_loses_its_open_connection(exchange: Exchange) -> None:
    account, key = await exchange.account()
    path = f"/accounts/{account}/api-keys"
    key_id = (await exchange.admin.get(path)).json()[0]["id"]
    async with exchange.socket(key) as socket:
        await socket.subscribe("status")
        await socket.wait_for("snapshot")
        await exchange.admin.delete(f"{path}/{key_id}")
        async with asyncio.timeout(3):
            await socket.connection.wait_closed()
        assert socket.connection.close_code == 1008


async def test_recovered_trades_are_announced(exchange: Exchange) -> None:
    kit = exchange.kit
    account, key = await exchange.account()
    async with exchange.client(key) as client, exchange.socket(key) as socket:
        limit = {"position_side": "long", "action": "open", "type": "limit", "quantity": "0.1"}
        body = limit | {"limit_price": "99000", "leverage": 20}
        await client.post(f"/accounts/{account}/orders", json=body)
        await kit.settle()
        await socket.subscribe(f"account:{account}")
        minute = NOW + 2 * MINUTE
        low = D(98000)
        kit.source.special = {minute: Candle(minute, low, low, low, low, D(1), D(1), 1, D(1), D(1))}
        kit.clock.advance(minutes=5)
        await kit.settle()
        await exchange.price("100000")
        (trade,) = (await socket.wait_for("recovery_finished"))["data"]
        assert (trade["price"], trade["is_recovered"]) == ("99000", True)
