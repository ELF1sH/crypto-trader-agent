"""Connects adapters to services. The only module that knows both sides."""

import shutil
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from exchange.adapters.binance.archive import BinanceArchive
from exchange.adapters.binance.rest import BinanceRest
from exchange.adapters.binance.stream import BinanceLiveFeed
from exchange.adapters.clock import SystemClock
from exchange.adapters.db.storage import SqlStorage
from exchange.adapters.fear_greed.client import AlternativeMeClient
from exchange.adapters.notifications.postgres import PostgresEngineLock, PostgresListener
from exchange.config import ApiSettings, Settings
from exchange.domain.market import Instrument
from exchange.services.accounts import AccountService
from exchange.services.events import Channel
from exchange.services.history import HistoryService
from exchange.services.live import LiveMarket
from exchange.services.market_data import MarketDataService
from exchange.services.orders import OrderService
from exchange.services.ports import Clock, EngineLock, EventListener, LiveFeed, Storage
from exchange.services.queries import AccountQueries, EquityService, MarketQueries
from exchange.services.trading import TradingService

API_CHANNELS = frozenset(Channel) - {Channel.ORDER_CREATED, Channel.ORDER_CANCELLED}
ENGINE_CHANNELS = frozenset({Channel.ORDER_CREATED, Channel.ORDER_CANCELLED})


@dataclass(frozen=True, slots=True)
class ApiParts:
    clock: Clock
    storage: Storage
    live: LiveMarket
    listener: EventListener
    accounts: AccountService
    orders: OrderService
    account_queries: AccountQueries
    market_queries: MarketQueries
    instrument: Instrument
    free_disk_bytes: Callable[[], int]


@dataclass(frozen=True, slots=True)
class EngineParts:
    clock: Clock
    storage: Storage
    instrument: Instrument
    feed: LiveFeed
    listener: EventListener
    lock: EngineLock
    market_data: MarketDataService
    trading: TradingService
    equity: EquityService


def system_clock() -> Clock:
    return SystemClock()


def _database(settings: Settings, name: str, *, connections: int) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=connections,
        max_overflow=connections,
        pool_pre_ping=True,
        connect_args={
            "timeout": 10,
            "command_timeout": 120,
            "server_settings": {"application_name": name, "lock_timeout": "10s", "jit": "off"},
        },
    )


def _listener_dsn(settings: Settings) -> str:
    url = make_url(settings.database_url.get_secret_value())
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


async def _instrument(storage: Storage, symbol: str) -> Instrument:
    async with storage.read() as tx:
        instrument = await tx.market.instrument(symbol)
    if instrument is None:
        raise LookupError(f"there is no instrument {symbol} in the database")
    return instrument


@asynccontextmanager
async def _http(url: str) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=url, timeout=httpx.Timeout(20, connect=10)) as client:
        yield client


@asynccontextmanager
async def build_api(settings: ApiSettings) -> AsyncIterator[ApiParts]:
    database = _database(settings, "exchange-api", connections=10)
    try:
        clock = SystemClock()
        storage = SqlStorage(database, uuid.uuid7)
        instrument = await _instrument(storage, settings.symbol)
        live = LiveMarket(clock)
        accounts = AccountService(
            storage,
            clock,
            uuid.uuid7,
            live,
            instrument.id,
            settings.admin_api_key.get_secret_value(),
        )
        yield ApiParts(
            clock=clock,
            storage=storage,
            live=live,
            listener=PostgresListener(_listener_dsn(settings), API_CHANNELS),
            accounts=accounts,
            orders=OrderService(storage, clock, uuid.uuid7, live),
            account_queries=AccountQueries(storage, accounts),
            market_queries=MarketQueries(storage, clock),
            instrument=instrument,
            free_disk_bytes=lambda: shutil.disk_usage(settings.disk_path).free,
        )
    finally:
        await database.dispose()


@asynccontextmanager
async def _market_data(
    settings: Settings, storage: Storage, instrument: Instrument
) -> AsyncIterator[MarketDataService]:
    clock = SystemClock()
    async with (
        _http(settings.binance_rest_url) as binance,
        _http(settings.fear_greed_url) as fear_greed,
    ):
        yield MarketDataService(
            storage,
            BinanceRest(binance, clock),
            AlternativeMeClient(fear_greed),
            clock,
            instrument,
        )


@asynccontextmanager
async def build_engine(settings: Settings) -> AsyncIterator[EngineParts]:
    database = _database(settings, "exchange-engine", connections=5)
    try:
        clock = SystemClock()
        storage = SqlStorage(database, uuid.uuid7)
        instrument = await _instrument(storage, settings.symbol)
        async with _market_data(settings, storage, instrument) as market_data:
            yield EngineParts(
                clock=clock,
                storage=storage,
                instrument=instrument,
                feed=BinanceLiveFeed(settings.binance_stream_url),
                listener=PostgresListener(_listener_dsn(settings), ENGINE_CHANNELS),
                lock=PostgresEngineLock(_listener_dsn(settings)),
                market_data=market_data,
                trading=TradingService(storage, clock, instrument),
                equity=EquityService(storage, clock),
            )
    finally:
        await database.dispose()


@asynccontextmanager
async def build_history_loader(settings: Settings) -> AsyncIterator[HistoryService]:
    database = _database(settings, "exchange-history-loader", connections=12)
    try:
        storage = SqlStorage(database, uuid.uuid7)
        instrument = await _instrument(storage, settings.symbol)
        async with (
            _market_data(settings, storage, instrument) as market_data,
            _http(f"{settings.binance_archive_url}/") as archive,
        ):
            yield HistoryService(
                storage, BinanceArchive(archive), market_data, SystemClock(), instrument
            )
    finally:
        await database.dispose()
