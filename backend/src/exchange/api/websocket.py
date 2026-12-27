"""Live updates over one WebSocket connection. See docs/api.md, section 7."""

import asyncio
import json
import logging
from collections import deque
from collections.abc import Iterable, Sequence
from contextlib import suppress
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from exchange.api.dependencies import KEY_HEADER
from exchange.api.schemas import (
    AccountOut,
    CandleOut,
    OrderBookOut,
    OrderOut,
    PositionOut,
    StatusOut,
    TickerOut,
    TradeOut,
)
from exchange.bootstrap import ApiParts
from exchange.services.accounts import Principal
from exchange.services.errors import InvalidApiKeyError
from exchange.services.events import (
    AccountUpdated,
    CandleSaved,
    EngineStatus,
    Event,
    MarketTick,
    RecoveryFinished,
)
from exchange.services.types import (
    MINUTE,
    Interval,
    OrderStatus,
    PositionStatus,
    floor_time,
)

log = logging.getLogger(__name__)
router = APIRouter()

LONGEST_QUEUE = 2_000
STATUS_CHECK_SECONDS = 0.5
MANY = 1_000
UNFINISHED = (OrderStatus.PENDING, OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED)
POLICY_VIOLATION = 1008
TOO_SLOW = 1013


class ClientMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["subscribe", "unsubscribe"]
    channels: list[str] = Field(min_length=1, max_length=50)


class ChannelError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Connection:
    """One client. Old prices may be skipped for a slow client, account messages never."""

    def __init__(self, socket: WebSocket, principal: Principal) -> None:
        self.socket = socket
        self.principal = principal
        self.channels: set[str] = set()
        self._messages: deque[dict[str, Any]] = deque()
        self._newest: dict[str, dict[str, Any]] = {}
        self._ready = asyncio.Event()
        self._close_code: int | None = None

    def send(self, message: dict[str, Any]) -> None:
        self._messages.append(message)
        if len(self._messages) > LONGEST_QUEUE:
            self.close(TOO_SLOW)
        self._ready.set()

    def send_newest(self, message: dict[str, Any]) -> None:
        """Replaces an older message of the same channel that is still waiting."""
        self._newest[message["channel"]] = message
        self._ready.set()

    def close(self, code: int) -> None:
        self._close_code = code
        self._ready.set()

    async def write(self) -> None:
        """Runs until the connection should be closed."""
        while True:
            await self._ready.wait()
            self._ready.clear()
            while self._messages or self._newest:
                if self._close_code is not None:
                    break
                if self._messages:
                    message = self._messages.popleft()
                else:
                    message = self._newest.pop(next(iter(self._newest)))
                await self.socket.send_text(json.dumps(message, separators=(",", ":")))
            if self._close_code is not None:
                await self.socket.close(self._close_code)
                return


class Hub:
    """Knows every connection, and turns engine events into messages."""

    def __init__(self, parts: ApiParts) -> None:
        self._parts = parts
        self._symbol = parts.instrument.symbol
        self._connections: set[Connection] = set()
        self._status: EngineStatus | None = None

    # --- Connections -----------------------------------------------------------------------

    def add(self, connection: Connection) -> None:
        self._connections.add(connection)

    def remove(self, connection: Connection) -> None:
        self._connections.discard(connection)

    def disconnect_keys(self, key_ids: Iterable[UUID]) -> None:
        """A revoked key must stop working at once, also on open connections."""
        revoked = set(key_ids)
        for connection in self._connections:
            if connection.principal.key_id in revoked:
                connection.close(POLICY_VIOLATION)

    def _subscribers(self, channel: str) -> list[Connection]:
        return [c for c in self._connections if channel in c.channels]

    def _message(self, channel: str | None, kind: str, data: Any) -> dict[str, Any]:
        time: datetime = self._parts.clock.now()
        if isinstance(data, BaseModel):
            data = data.model_dump(mode="json")
        elif isinstance(data, list):
            data = [r.model_dump(mode="json") if isinstance(r, BaseModel) else r for r in data]
        elif isinstance(data, dict):
            data = {
                key: value.model_dump(mode="json")
                if isinstance(value, BaseModel)
                else [row.model_dump(mode="json") for row in value]
                for key, value in data.items()
            }
        return {
            "channel": channel,
            "type": kind,
            "time": time.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "data": data,
        }

    # --- Client messages -------------------------------------------------------------------

    async def receive(self, connection: Connection, text: str) -> None:
        try:
            message = ClientMessage.model_validate_json(text)
        except ValidationError:
            self._send_error(connection, "invalid_request", "This message is not understood.")
            return
        accepted: list[str] = []
        for channel in dict.fromkeys(message.channels):
            try:
                self._check_channel(connection.principal, channel)
            except ChannelError as error:
                self._send_error(connection, error.code, str(error), channel)
            else:
                accepted.append(channel)
        if not accepted:
            return
        if message.action == "unsubscribe":
            connection.channels.difference_update(accepted)
            connection.send(self._message(None, "unsubscribed", accepted))
            return
        # Subscribing comes first, so nothing is missed while the snapshot is being read.
        connection.channels.update(accepted)
        connection.send(self._message(None, "subscribed", accepted))
        for channel in accepted:
            await self._send_snapshot(connection, channel)

    def _send_error(
        self, connection: Connection, code: str, text: str, channel: str | None = None
    ) -> None:
        connection.send(
            self._message(channel, "error", None) | {"data": {"code": code, "message": text}}
        )

    @staticmethod
    def _check_channel(principal: Principal, channel: str) -> None:
        if channel in {"ticker", "order_book", "status"}:
            return
        kind, _, value = channel.partition(":")
        if kind == "candles" and value in set(Interval):
            return
        if kind == "account":
            try:
                account_id = UUID(value)
            except ValueError:
                account_id = None
            if account_id is not None and str(account_id) == value:
                if principal.can_access(account_id):
                    return
                raise ChannelError("not_found", "There is no such account.")
        raise ChannelError("invalid_request", "There is no such channel.")

    # --- Snapshots -------------------------------------------------------------------------

    async def _send_snapshot(self, connection: Connection, channel: str) -> None:
        data = await self._snapshot(channel)
        if data is None:
            if channel.startswith("account:"):
                connection.channels.discard(channel)
                self._send_error(connection, "not_found", "There is no such account.", channel)
            return
        connection.send(self._message(channel, "snapshot", data))

    async def _snapshot(self, channel: str) -> Any:
        tick = self._parts.live.tick
        kind, _, value = channel.partition(":")
        match kind:
            case "ticker":
                return self._ticker(tick) if tick else None
            case "order_book":
                return self._book(tick) if tick else None
            case "status":
                return self._status_now()
            case "candles":
                return await self._newest_candle(Interval(value))
            case _:
                return await self._account_snapshot(UUID(value))

    async def _account_snapshot(self, account_id: UUID) -> dict[str, Any] | None:
        if not await self._parts.accounts.exists(account_id):
            return None
        summary = await self._parts.accounts.summary(account_id)
        async with self._parts.storage.read() as tx:
            positions = await tx.trading.list_positions(
                account_id, limit=MANY, status=PositionStatus.OPEN
            )
            orders = await tx.trading.list_orders(account_id, limit=MANY, statuses=UNFINISHED)
        return {
            "account": AccountOut.build(summary),
            "positions": [PositionOut.model_validate(row) for row in positions],
            "orders": [OrderOut.model_validate(row) for row in orders],
        }

    def _ticker(self, tick: MarketTick) -> TickerOut:
        return TickerOut.build(self._symbol, tick, is_stale=self._parts.live.is_stale)

    def _book(self, tick: MarketTick) -> OrderBookOut:
        return OrderBookOut.build(self._symbol, tick.time, tick.book.bids, tick.book.asks)

    def _status_now(self) -> StatusOut:
        age = self._parts.live.price_age
        return StatusOut(
            status=self._parts.live.status,
            price_age_seconds=round(age.total_seconds(), 1) if age is not None else None,
        )

    async def _newest_candle(self, interval: Interval) -> CandleOut | None:
        found = await self._parts.market_queries.candles(
            self._symbol, interval, mark=False, start=None, end=None, limit=1
        )
        return CandleOut.model_validate(found[-1]) if found else None

    # --- Engine events ---------------------------------------------------------------------

    async def on_connect(self) -> None:
        """Notifications may have been lost, so every account gets a new snapshot."""
        for connection in list(self._connections):
            for channel in [c for c in connection.channels if c.startswith("account:")]:
                await self._send_snapshot(connection, channel)

    async def on_event(self, event: Event) -> None:
        self._parts.live.apply(event)
        match event:
            case MarketTick():
                for channel, data in (
                    ("ticker", self._ticker(event)),
                    ("order_book", self._book(event)),
                ):
                    if subscribers := self._subscribers(channel):
                        message = self._message(channel, channel, data)
                        for connection in subscribers:
                            connection.send_newest(message)
            case CandleSaved(_, open_time):
                await self._send_candles(open_time)
            case AccountUpdated():
                await self._send_account(event)
            case RecoveryFinished(account_id, since):
                await self._send_recovery(account_id, since)
            case _:
                self._send_status()

    async def watch_status(self) -> None:
        """Prices become stale by silence, which no event announces."""
        while True:
            self._send_status()
            await asyncio.sleep(STATUS_CHECK_SECONDS)

    def _send_status(self) -> None:
        status = self._parts.live.status
        if status is self._status:
            return
        self._status = status
        self._broadcast("status", [("status", self._status_now())])

    def _broadcast(self, channel: str, messages: Sequence[tuple[str, Any]]) -> None:
        subscribers = self._subscribers(channel)
        for kind, data in messages:
            message = self._message(channel, kind, data)
            for connection in subscribers:
                connection.send(message)

    async def _send_candles(self, open_time: datetime) -> None:
        end = open_time + MINUTE
        for interval in Interval:
            channel = f"candles:{interval}"
            is_finished = floor_time(end, interval.duration) == end
            if is_finished and self._subscribers(channel):
                candle = await self._newest_candle(interval)
                if candle is not None:
                    self._broadcast(channel, [("candle", candle)])

    async def _send_account(self, event: AccountUpdated) -> None:
        channel = f"account:{event.account_id}"
        if not self._subscribers(channel):
            return
        async with self._parts.storage.read() as tx:
            orders = await tx.trading.list_orders(event.account_id, limit=MANY, ids=event.order_ids)
            trades = await tx.trading.list_trades(event.account_id, limit=MANY, ids=event.trade_ids)
            positions = await tx.trading.list_positions(
                event.account_id, limit=MANY, ids=event.position_ids
            )
        summary = await self._parts.accounts.summary(event.account_id)
        self._broadcast(
            channel,
            [
                *(("order_updated", OrderOut.model_validate(row)) for row in reversed(orders)),
                *(("trade_created", TradeOut.model_validate(row)) for row in reversed(trades)),
                *(("position_updated", PositionOut.model_validate(r)) for r in reversed(positions)),
                ("balance_updated", AccountOut.build(summary)),
            ],
        )

    async def _send_recovery(self, account_id: UUID, since: datetime) -> None:
        channel = f"account:{account_id}"
        if not self._subscribers(channel):
            return
        async with self._parts.storage.read() as tx:
            trades = await tx.trading.list_trades(account_id, limit=MANY, recovered_since=since)
        rows = [TradeOut.model_validate(trade) for trade in reversed(trades)]
        self._broadcast(channel, [("recovery_finished", rows)])


@router.websocket("/ws")
async def websocket(socket: WebSocket) -> None:
    parts: ApiParts = socket.app.state.parts
    hub: Hub = socket.app.state.hub
    await socket.accept()
    try:
        principal = await parts.accounts.authenticate(socket.headers.get(KEY_HEADER))
    except InvalidApiKeyError as error:
        await socket.close(POLICY_VIOLATION, error.message)
        return

    connection = Connection(socket, principal)
    hub.add(connection)

    async def read() -> None:
        while True:
            await hub.receive(connection, await socket.receive_text())

    tasks = [asyncio.create_task(read()), asyncio.create_task(connection.write())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            with suppress(WebSocketDisconnect, RuntimeError):
                task.result()
    finally:
        hub.remove(connection)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
