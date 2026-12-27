"""Placing and cancelling orders. The engine decides later what happens to a saved order."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from exchange.domain.entities import Order
from exchange.domain.formulas import ZERO
from exchange.domain.market import Instrument
from exchange.domain.types import (
    UNFINISHED_ORDER_STATUSES,
    AccountStatus,
    OrderAction,
    OrderType,
    PositionSide,
)
from exchange.services.errors import (
    AccountClosedError,
    InvalidRequestError,
    NotFoundError,
    OrderAlreadyFinalError,
)
from exchange.services.events import OrderCancelled, OrderCreated, account_updates
from exchange.services.live import LiveMarket
from exchange.services.ports import Clock, IdFactory, Storage, Transaction

TRIGGER_TYPES = frozenset({OrderType.STOP_LOSS, OrderType.TAKE_PROFIT})
ALL_ORDERS = 10_000


@dataclass(frozen=True, slots=True)
class NewOrder:
    symbol: str
    position_side: PositionSide
    action: OrderAction
    type: OrderType
    quantity: Decimal
    leverage: int | None = None
    limit_price: Decimal | None = None
    trigger_price: Decimal | None = None
    client_order_id: str | None = None


def check_order(new: NewOrder, instrument: Instrument) -> None:
    """Checks that need nothing but the order itself."""

    def refuse(message: str, field: str) -> None:
        raise InvalidRequestError(message, field=field)

    if new.type is OrderType.LIQUIDATION:
        refuse("Liquidation orders are created only by the engine.", "type")
    if (new.type is OrderType.LIMIT) != (new.limit_price is not None):
        refuse("limit_price is required for limit orders, and only for them.", "limit_price")
    if (new.type in TRIGGER_TYPES) != (new.trigger_price is not None):
        refuse(
            "trigger_price is required for stop_loss and take_profit orders, and only for them.",
            "trigger_price",
        )
    if new.type in TRIGGER_TYPES and new.action is not OrderAction.CLOSE:
        refuse("stop_loss and take_profit orders must have action close.", "action")
    if (new.action is OrderAction.OPEN) != (new.leverage is not None):
        refuse("leverage is required for opening orders, and only for them.", "leverage")
    if new.leverage is not None and not 1 <= new.leverage <= instrument.max_leverage:
        refuse(f"leverage must be from 1 to {instrument.max_leverage}.", "leverage")
    if new.quantity <= ZERO or new.quantity % instrument.quantity_step != ZERO:
        refuse(
            f"quantity must be a multiple of {instrument.quantity_step.normalize():f}.", "quantity"
        )
    for field, price in (("limit_price", new.limit_price), ("trigger_price", new.trigger_price)):
        if price is not None and (price <= ZERO or price % instrument.price_step != ZERO):
            refuse(f"{field} must be a multiple of {instrument.price_step.normalize():f}.", field)


class OrderService:
    def __init__(self, storage: Storage, clock: Clock, new_id: IdFactory, live: LiveMarket) -> None:
        self._storage = storage
        self._clock = clock
        self._new_id = new_id
        self._live = live

    async def place(self, account_id: UUID, new: NewOrder) -> tuple[Order, bool]:
        """Returns the order, and whether it is new. A repeated ID returns the first order."""
        async with self._storage.begin() as tx:
            account = await tx.accounts.lock(account_id)
            if account is None:
                raise NotFoundError("There is no such account.")
            if new.client_order_id is not None:
                first = await tx.trading.find_order(account_id, new.client_order_id)
                if first is not None:
                    return first, False
            if account.status is AccountStatus.CLOSED:
                raise AccountClosedError("This account is closed.")
            instrument = await tx.market.instrument(new.symbol)
            if instrument is None or not instrument.is_active:
                raise InvalidRequestError(f"Unknown symbol: {new.symbol}.", field="symbol")
            check_order(new, instrument)
            tick = self._live.require_live()
            if new.action is OrderAction.OPEN:
                value = new.quantity * (new.limit_price or tick.last_price)
                if value < instrument.min_order_value:
                    raise InvalidRequestError(
                        f"An opening order must be worth at least "
                        f"{instrument.min_order_value.normalize():f} USDT.",
                        field="quantity",
                    )
            now = self._clock.now()
            order = Order(
                id=self._new_id(),
                account_id=account_id,
                instrument_id=instrument.id,
                client_order_id=new.client_order_id,
                position_side=new.position_side,
                action=new.action,
                type=new.type,
                quantity=new.quantity,
                leverage=new.leverage,
                limit_price=new.limit_price,
                trigger_price=new.trigger_price,
                created_at=now,
                updated_at=now,
            )
            await tx.trading.add_order(order)
            await tx.events.publish(OrderCreated(order.id))
            await self._announce(tx, account_id, [order])
        return order, True

    async def cancel(self, account_id: UUID, order_id: UUID) -> Order:
        async with self._storage.begin() as tx:
            await self._lock(tx, account_id)
            order = await tx.trading.get_order(order_id)
            if order is None or order.account_id != account_id:
                raise NotFoundError("There is no such order.")
            if order.is_final:
                raise OrderAlreadyFinalError(
                    f"The order is already {order.status}.", status=order.status.value
                )
            await self._cancel(tx, account_id, [order])
        return order

    async def cancel_all(self, account_id: UUID) -> list[Order]:
        async with self._storage.begin() as tx:
            await self._lock(tx, account_id)
            orders = await tx.trading.list_orders(
                account_id, limit=ALL_ORDERS, statuses=UNFINISHED_ORDER_STATUSES
            )
            await self._cancel(tx, account_id, orders)
        return orders

    async def _cancel(self, tx: Transaction, account_id: UUID, orders: list[Order]) -> None:
        now = self._clock.now()
        for order in orders:
            order.cancel(now)
            await tx.trading.save_order(order)
            await tx.events.publish(OrderCancelled(order.id, account_id))
        if orders:
            await self._announce(tx, account_id, orders)

    @staticmethod
    async def _announce(tx: Transaction, account_id: UUID, orders: list[Order]) -> None:
        for event in account_updates(account_id, [order.id for order in orders], [], []):
            await tx.events.publish(event)

    @staticmethod
    async def _lock(tx: Transaction, account_id: UUID) -> None:
        if await tx.accounts.lock(account_id) is None:
            raise NotFoundError("There is no such account.")
