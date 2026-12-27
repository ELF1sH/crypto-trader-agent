"""The API application."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from exchange.api.errors import add_error_handlers
from exchange.api.routes import accounts, admin, market, system
from exchange.api.websocket import Hub
from exchange.api.websocket import router as websocket_router
from exchange.bootstrap import ApiParts

PREFIX = "/api/v1"
DESCRIPTION = """
A simulated BTC futures exchange: real market data from Binance, fake money.

- Enter an API key through **Authorize** to try the endpoints. Requests sent from this page are
  real: they place real simulated orders.
- Prices, quantities and money are strings. Times are in UTC.
- Live updates come over a WebSocket at `/api/v1/ws`, which this page cannot describe. See
  `backend/docs/api.md`.
"""


def create_app(open_parts: Callable[[], AbstractAsyncContextManager[ApiParts]]) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_parts() as parts:
            hub = Hub(parts)
            app.state.parts = parts
            app.state.hub = hub
            tasks = [
                asyncio.create_task(parts.listener.run(hub.on_event, hub.on_connect)),
                asyncio.create_task(hub.watch_status()),
            ]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(
        title="Crypto trader exchange",
        version="1",
        description=DESCRIPTION,
        lifespan=lifespan,
        redoc_url=None,
    )
    add_error_handlers(app)
    for router in (market.router, admin.router, accounts.router, system.router, websocket_router):
        app.include_router(router, prefix=PREFIX)
    return app
