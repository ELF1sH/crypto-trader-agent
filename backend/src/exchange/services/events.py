"""Messages between the engine and the API, sent through Postgres notifications.

They only say that something changed. The data itself is read from the database. The market tick
is the exception: it carries the prices.
"""

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from exchange.domain.market import BookLevel, OrderBook

MAX_PAYLOAD_BYTES = 7_999
IDS_PER_EVENT = 100


class EngineStatus(StrEnum):
    LIVE = "live"
    STALE = "stale"
    RECOVERING = "recovering"


@dataclass(frozen=True, slots=True)
class OrderCreated:
    order_id: UUID


@dataclass(frozen=True, slots=True)
class OrderCancelled:
    order_id: UUID
    account_id: UUID


@dataclass(frozen=True, slots=True)
class AccountUpdated:
    account_id: UUID
    order_ids: tuple[UUID, ...] = ()
    position_ids: tuple[UUID, ...] = ()
    trade_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class RecoveryFinished:
    account_id: UUID
    since: datetime
    """Recovered trades from this moment on belong to the finished recovery."""


@dataclass(frozen=True, slots=True)
class CandleSaved:
    instrument_id: int
    open_time: datetime


@dataclass(frozen=True, slots=True)
class EngineStatusChanged:
    status: EngineStatus


@dataclass(frozen=True, slots=True)
class MarketTick:
    instrument_id: int
    time: datetime
    """The oldest of the last price, mark price and book times, so it shows the real age."""
    last_price: Decimal
    mark_price: Decimal
    book: OrderBook


type Event = (
    OrderCreated
    | OrderCancelled
    | AccountUpdated
    | RecoveryFinished
    | CandleSaved
    | EngineStatusChanged
    | MarketTick
)


class Channel(StrEnum):
    ORDER_CREATED = "order_created"
    ORDER_CANCELLED = "order_cancelled"
    ACCOUNT_UPDATED = "account_updated"
    RECOVERY_FINISHED = "recovery_finished"
    CANDLE_SAVED = "candle_saved"
    ENGINE_STATUS = "engine_status"
    MARKET_TICK = "market_tick"


def account_updates(
    account_id: UUID,
    order_ids: Sequence[UUID],
    position_ids: Sequence[UUID],
    trade_ids: Sequence[UUID],
) -> Iterator[AccountUpdated]:
    """Split a large change into several events, because a notification has a size limit."""
    longest = max(len(order_ids), len(position_ids), len(trade_ids), 1)
    step = IDS_PER_EVENT // 3
    for start in range(0, longest, step):
        part = slice(start, start + step)
        yield AccountUpdated(
            account_id, tuple(order_ids[part]), tuple(position_ids[part]), tuple(trade_ids[part])
        )


def _levels(levels: Sequence[BookLevel]) -> list[list[str]]:
    return [[str(level.price), str(level.quantity)] for level in levels]


def encode(event: Event) -> tuple[Channel, str]:
    channel: Channel
    data: Any
    match event:
        case OrderCreated(order_id):
            channel, data = Channel.ORDER_CREATED, str(order_id)
        case OrderCancelled(order_id, account_id):
            channel, data = Channel.ORDER_CANCELLED, [str(order_id), str(account_id)]
        case AccountUpdated(account_id, orders, positions, trades):
            channel = Channel.ACCOUNT_UPDATED
            data = [
                str(account_id),
                *([str(i) for i in ids] for ids in (orders, positions, trades)),
            ]
        case RecoveryFinished(account_id, since):
            channel, data = Channel.RECOVERY_FINISHED, [str(account_id), since.isoformat()]
        case CandleSaved(instrument_id, open_time):
            channel, data = Channel.CANDLE_SAVED, [instrument_id, open_time.isoformat()]
        case EngineStatusChanged(status):
            channel, data = Channel.ENGINE_STATUS, status.value
        case MarketTick(instrument_id, time, last, mark, book):
            channel = Channel.MARKET_TICK
            data = [
                instrument_id,
                time.isoformat(),
                str(last),
                str(mark),
                _levels(book.bids),
                _levels(book.asks),
            ]
    payload = json.dumps(data, separators=(",", ":"))
    if len(payload.encode()) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"notification on {channel} is too large")
    return channel, payload


def _book_side(levels: list[list[str]]) -> tuple[BookLevel, ...]:
    return tuple(BookLevel(Decimal(price), Decimal(quantity)) for price, quantity in levels)


def _ids(values: list[str]) -> tuple[UUID, ...]:
    return tuple(UUID(value) for value in values)


def decode(channel: str, payload: str) -> Event:
    data = json.loads(payload)
    match Channel(channel):
        case Channel.ORDER_CREATED:
            return OrderCreated(UUID(data))
        case Channel.ORDER_CANCELLED:
            return OrderCancelled(UUID(data[0]), UUID(data[1]))
        case Channel.ACCOUNT_UPDATED:
            return AccountUpdated(UUID(data[0]), _ids(data[1]), _ids(data[2]), _ids(data[3]))
        case Channel.RECOVERY_FINISHED:
            return RecoveryFinished(UUID(data[0]), datetime.fromisoformat(data[1]))
        case Channel.CANDLE_SAVED:
            return CandleSaved(data[0], datetime.fromisoformat(data[1]))
        case Channel.ENGINE_STATUS:
            return EngineStatusChanged(EngineStatus(data))
        case Channel.MARKET_TICK:
            return MarketTick(
                instrument_id=data[0],
                time=datetime.fromisoformat(data[1]),
                last_price=Decimal(data[2]),
                mark_price=Decimal(data[3]),
                book=OrderBook(_book_side(data[4]), _book_side(data[5])),
            )
