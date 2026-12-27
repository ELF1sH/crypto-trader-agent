"""One account: its state, orders and history. An account key reaches only its own account."""

from datetime import timedelta
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from exchange.api.dependencies import (
    AccountId,
    AnyKey,
    Cursor,
    Limit,
    Parts,
    cut_page,
    read_number_cursor,
    read_page_key,
    read_time_cursor,
)
from exchange.api.errors import describe
from exchange.api.routes.market import End, Start, time_page
from exchange.api.schemas import (
    AccountOut,
    EquityOut,
    LedgerEntryOut,
    LeverageIn,
    MeOut,
    OrderDetailsOut,
    OrderIn,
    OrderOut,
    Page,
    PositionOut,
    StatisticsOut,
    TradeOut,
)
from exchange.services.orders import NewOrder
from exchange.services.types import Interval, OrderStatus, OrderType, PositionSide, PositionStatus


class EquityInterval(StrEnum):
    M5 = "5m"
    H1 = "1h"
    D1 = "1d"

    @property
    def step(self) -> timedelta | None:
        """Snapshots are saved every 5 minutes, so the shortest interval needs no selection."""
        return None if self is EquityInterval.M5 else Interval(self.value).duration


router = APIRouter(responses=describe("invalid_api_key", "invalid_request"))
account = APIRouter(prefix="/accounts/{account_id}", responses=describe("not_found"))


@router.get("/me", tags=["Accounts"], summary="Who this key belongs to")
async def me(principal: AnyKey) -> MeOut:
    return MeOut(role="admin" if principal.is_admin else "account", account_id=principal.account_id)


@account.get("", tags=["Accounts"], summary="Balance, equity and margin")
async def get_account(account_id: AccountId, parts: Parts) -> AccountOut:
    return AccountOut.build(await parts.accounts.summary(account_id))


@account.put(
    "/leverage",
    tags=["Accounts"],
    summary="Change leverage",
    description="Only while the account has no open positions and no unfinished orders.",
    responses=describe("account_not_empty", "account_closed"),
)
async def change_leverage(account_id: AccountId, change: LeverageIn, parts: Parts) -> AccountOut:
    await parts.accounts.change_leverage(account_id, change.leverage)
    return AccountOut.build(await parts.accounts.summary(account_id))


@account.post(
    "/orders",
    tags=["Orders"],
    summary="Place an order",
    description=(
        "The answer means that the order was saved, **not** that it was filled. The result "
        "arrives over WebSocket a moment later, or can be read here again. A repeated "
        "`client_order_id` returns the first order with status `200`."
    ),
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"model": OrderOut, "description": "This `client_order_id` was used before"},
        **describe("account_closed", "prices_stale"),
    },
)
async def place_order(
    account_id: AccountId, order: OrderIn, parts: Parts, response: Response
) -> OrderOut:
    placed, is_new = await parts.orders.place(account_id, NewOrder(**order.model_dump()))
    if not is_new:
        response.status_code = status.HTTP_200_OK
    return OrderOut.model_validate(placed)


@account.get("/orders", tags=["Orders"], summary="Orders, newest first")
async def list_orders(
    account_id: AccountId,
    parts: Parts,
    order_status: Annotated[list[OrderStatus] | None, Query(alias="status")] = None,
    order_type: Annotated[list[OrderType] | None, Query(alias="type")] = None,
    position_side: PositionSide | None = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[OrderOut]:
    async with parts.storage.read() as tx:
        found = await tx.trading.list_orders(
            account_id,
            limit=limit + 1,
            after=read_page_key(cursor),
            statuses=order_status or (),
            types=order_type or (),
            side=position_side,
        )
    page, following = cut_page(found, limit, lambda order: (order.created_at, order.id))
    return Page(items=[OrderOut.model_validate(order) for order in page], next_cursor=following)


@account.get("/orders/{order_id}", tags=["Orders"], summary="One order with its trades")
async def get_order(account_id: AccountId, order_id: UUID, parts: Parts) -> OrderDetailsOut:
    order, trades = await parts.account_queries.order(account_id, order_id)
    return OrderDetailsOut(
        **OrderOut.model_validate(order).model_dump(),
        trades=[TradeOut.build(trade) for trade in trades],
    )


@account.delete(
    "/orders/{order_id}",
    tags=["Orders"],
    summary="Cancel an order",
    description="Also works while prices are stale. The filled part stays valid.",
    responses=describe("order_already_final"),
)
async def cancel_order(account_id: AccountId, order_id: UUID, parts: Parts) -> OrderOut:
    return OrderOut.model_validate(await parts.orders.cancel(account_id, order_id))


@account.delete("/orders", tags=["Orders"], summary="Cancel all unfinished orders")
async def cancel_all_orders(account_id: AccountId, parts: Parts) -> list[OrderOut]:
    return [OrderOut.model_validate(order) for order in await parts.orders.cancel_all(account_id)]


@account.get("/positions", tags=["History"], summary="Positions, newest first")
async def list_positions(
    account_id: AccountId,
    parts: Parts,
    position_status: Annotated[PositionStatus | None, Query(alias="status")] = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[PositionOut]:
    async with parts.storage.read() as tx:
        found = await tx.trading.list_positions(
            account_id, limit=limit + 1, after=read_page_key(cursor), status=position_status
        )
    page, following = cut_page(found, limit, lambda position: (position.opened_at, position.id))
    return Page(items=[PositionOut.model_validate(row) for row in page], next_cursor=following)


@account.get("/trades", tags=["History"], summary="Trades, newest first")
async def list_trades(
    account_id: AccountId, parts: Parts, limit: Limit = 100, cursor: Cursor = None
) -> Page[TradeOut]:
    async with parts.storage.read() as tx:
        found = await tx.trading.list_trades(
            account_id, limit=limit + 1, after=read_page_key(cursor)
        )
    page, following = cut_page(found, limit, lambda saved: (saved.trade.executed_at, saved.id))
    return Page(items=[TradeOut.build(row) for row in page], next_cursor=following)


@account.get("/ledger", tags=["History"], summary="Every balance change, newest first")
async def list_ledger(
    account_id: AccountId, parts: Parts, limit: Limit = 100, cursor: Cursor = None
) -> Page[LedgerEntryOut]:
    async with parts.storage.read() as tx:
        found = await tx.trading.list_ledger(
            account_id, limit=limit + 1, after=read_number_cursor(cursor)
        )
    page, following = cut_page(found, limit, lambda saved: (saved.id,))
    return Page(items=[LedgerEntryOut.build(row) for row in page], next_cursor=following)


@account.get("/equity", tags=["History"], summary="Balance and equity over time, oldest first")
async def list_equity(
    account_id: AccountId,
    parts: Parts,
    interval: Annotated[
        EquityInterval, Query(description="The last value of each interval. `5m` returns all")
    ] = EquityInterval.M5,
    start: Start = None,
    end: End = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> Page[EquityOut]:
    start = read_time_cursor(cursor) or start
    async with parts.storage.read() as tx:
        found = await tx.trading.list_equity(
            account_id, start=start, end=end, limit=limit, step=interval.step
        )
    return time_page(found, EquityOut, lambda snapshot: snapshot.time, limit, start)


@account.get("/stats", tags=["History"], summary="Statistics since creation or the last reset")
async def statistics(account_id: AccountId, parts: Parts) -> StatisticsOut:
    return StatisticsOut.model_validate(await parts.account_queries.statistics(account_id))


router.include_router(account)
