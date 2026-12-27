"""Market data, for any valid key."""

from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from exchange.api.dependencies import (
    Cursor,
    Limit,
    Parts,
    get_principal,
    read_time_cursor,
    write_cursor,
)
from exchange.api.errors import describe
from exchange.api.schemas import (
    CandleOut,
    FearGreedOut,
    FundingRateOut,
    IndicatorsOut,
    InstrumentOut,
    MetricsOut,
    OrderBookOut,
    Page,
    TickerOut,
    Time,
)
from exchange.services.errors import NotFoundError, PricesStaleError
from exchange.services.events import MarketTick
from exchange.services.types import Interval

router = APIRouter(
    prefix="/market",
    tags=["Market data"],
    dependencies=[Depends(get_principal)],
    responses=describe("invalid_api_key", "invalid_request"),
)

Symbol = Annotated[str, Query(max_length=20)]
Start = Annotated[Time | None, Query(description="Included. Without it, the newest rows")]
End = Annotated[Time | None, Query(description="Included")]
MICROSECOND = timedelta(microseconds=1)


class PriceKind(StrEnum):
    LAST = "last"
    MARK = "mark"


def time_page[T, M: BaseModel](
    found: Sequence[T], model: type[M], time: Callable[[T], datetime], limit: int, start: object
) -> Page[M]:
    """Oldest first. Only a request with a start can have a next page."""
    more = start is not None and len(found) == limit
    return Page[M](
        items=[model.model_validate(row) for row in found],
        next_cursor=write_cursor(time(found[-1]) + MICROSECOND) if more else None,
    )


def _tick(parts: Parts, symbol: str) -> MarketTick:
    if symbol != parts.instrument.symbol:
        raise NotFoundError(f"Unknown symbol: {symbol}.")
    if parts.live.tick is None:
        raise PricesStaleError("No live prices yet.")
    return parts.live.tick


@router.get("/instruments", summary="Trading rules and fees")
async def instruments(parts: Parts) -> list[InstrumentOut]:
    async with parts.storage.read() as tx:
        return [InstrumentOut.model_validate(row) for row in await tx.market.instruments()]


@router.get("/ticker", summary="Current prices", responses=describe("not_found", "prices_stale"))
async def ticker(parts: Parts, symbol: Symbol = "BTCUSDT") -> TickerOut:
    return TickerOut.build(symbol, _tick(parts, symbol), is_stale=parts.live.is_stale)


@router.get(
    "/order-book",
    summary="The current 20 levels on each side",
    responses=describe("not_found", "prices_stale"),
)
async def order_book(parts: Parts, symbol: Symbol = "BTCUSDT") -> OrderBookOut:
    tick = _tick(parts, symbol)
    return OrderBookOut.build(symbol, tick.time, tick.book.bids, tick.book.asks)


@router.get("/candles", summary="Finished candles, oldest first")
async def candles(
    parts: Parts,
    interval: Interval = Interval.M1,
    price: PriceKind = PriceKind.LAST,
    symbol: Symbol = "BTCUSDT",
    start: Start = None,
    end: End = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[CandleOut]:
    start = read_time_cursor(cursor) or start
    found = await parts.market_queries.candles(
        symbol, interval, mark=price is PriceKind.MARK, start=start, end=end, limit=limit
    )
    return time_page(found, CandleOut, lambda candle: candle.open_time, limit, start)


@router.get("/indicators", summary="Indicator values for finished candles")
async def indicators(
    parts: Parts,
    names: Annotated[
        str,
        Query(
            max_length=300,
            description="Separated by commas: `sma_N`, `ema_N`, `rsi_N`, `atr_N`, `macd_12_26_9`",
            examples=["rsi_14,ema_20"],
        ),
    ],
    interval: Interval = Interval.H1,
    symbol: Symbol = "BTCUSDT",
    start: Start = None,
    end: End = None,
    limit: Limit = 100,
) -> IndicatorsOut:
    found = await parts.market_queries.indicators(
        symbol, interval, names.split(","), start=start, end=end, limit=limit
    )
    return IndicatorsOut(times=found.times, values=found.values)


@router.get("/funding-rates", summary="Funding history, oldest first")
async def funding_rates(
    parts: Parts,
    symbol: Symbol = "BTCUSDT",
    start: Start = None,
    end: End = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[FundingRateOut]:
    instrument = await parts.market_queries.instrument(symbol)
    start = read_time_cursor(cursor) or start
    async with parts.storage.read() as tx:
        found = await tx.market.funding_rates(instrument.id, start=start, end=end, limit=limit)
    return time_page(found, FundingRateOut, lambda rate: rate.funding_time, limit, start)


@router.get("/metrics", summary="Open interest and long/short ratios, oldest first")
async def metrics(
    parts: Parts,
    symbol: Symbol = "BTCUSDT",
    start: Start = None,
    end: End = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[MetricsOut]:
    instrument = await parts.market_queries.instrument(symbol)
    start = read_time_cursor(cursor) or start
    async with parts.storage.read() as tx:
        found = await tx.market.metrics(instrument.id, start=start, end=end, limit=limit)
    return time_page(found, MetricsOut, lambda row: row.time, limit, start)


@router.get("/order-book-snapshots", summary="Saved 20-level books, oldest first")
async def order_book_snapshots(
    parts: Parts,
    symbol: Symbol = "BTCUSDT",
    start: Start = None,
    end: End = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[OrderBookOut]:
    instrument = await parts.market_queries.instrument(symbol)
    start = read_time_cursor(cursor) or start
    async with parts.storage.read() as tx:
        found = await tx.market.book_snapshots(instrument.id, start=start, end=end, limit=limit)
    books = [OrderBookOut.build(symbol, row.time, row.book.bids, row.book.asks) for row in found]
    return time_page(books, OrderBookOut, lambda book: book.time, limit, start)


@router.get("/fear-greed", summary="Fear & Greed index, oldest first")
async def fear_greed(
    parts: Parts, start: date | None = None, end: date | None = None, limit: Limit = 100
) -> list[FearGreedOut]:
    async with parts.storage.read() as tx:
        found = await tx.market.fear_greed(start=start, end=end, limit=limit)
    return [FearGreedOut.model_validate(row) for row in found]
