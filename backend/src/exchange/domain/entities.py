"""Orders, positions and the records that explain every balance change."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from exchange.domain.errors import InvalidStateChangeError
from exchange.domain.formulas import ZERO
from exchange.domain.types import (
    ACTIVE_ORDER_STATUSES,
    AccountStatus,
    LedgerEntryType,
    Liquidity,
    OrderAction,
    OrderStatus,
    OrderType,
    PositionSide,
    PositionStatus,
    RejectReason,
)

ORDER_STATE_CHANGES: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING: frozenset({OrderStatus.OPEN, OrderStatus.REJECTED, OrderStatus.CANCELLED}),
    OrderStatus.OPEN: frozenset(
        {OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED, OrderStatus.CANCELLED}
    ),
    OrderStatus.PARTIALLY_FILLED: frozenset({OrderStatus.FILLED, OrderStatus.CANCELLED}),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
}

POSITION_STATE_CHANGES: dict[PositionStatus, frozenset[PositionStatus]] = {
    PositionStatus.OPEN: frozenset({PositionStatus.CLOSED, PositionStatus.LIQUIDATED}),
    PositionStatus.CLOSED: frozenset(),
    PositionStatus.LIQUIDATED: frozenset(),
}


@dataclass(slots=True)
class Account:
    id: UUID
    name: str
    starting_balance: Decimal
    balance: Decimal
    created_at: datetime
    updated_at: datetime
    status: AccountStatus = AccountStatus.ACTIVE
    last_reset_at: datetime | None = None

    @property
    def counted_since(self) -> datetime:
        """Statistics count from here."""
        return self.last_reset_at or self.created_at


@dataclass(slots=True)
class Order:
    id: UUID
    account_id: UUID
    instrument_id: int
    position_side: PositionSide
    action: OrderAction
    type: OrderType
    quantity: Decimal
    created_at: datetime
    updated_at: datetime
    client_order_id: str | None = None
    leverage: int | None = None
    """Only for opening orders, and always set for them."""
    limit_price: Decimal | None = None
    trigger_price: Decimal | None = None
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: Decimal = ZERO
    reserved_margin: Decimal = ZERO
    position_id: UUID | None = None
    reject_reason: RejectReason | None = None

    @property
    def remaining(self) -> Decimal:
        return self.quantity - self.filled_quantity

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_ORDER_STATUSES

    @property
    def is_final(self) -> bool:
        return not ORDER_STATE_CHANGES[self.status]

    def change_status(self, status: OrderStatus, now: datetime) -> None:
        if status not in ORDER_STATE_CHANGES[self.status]:
            raise InvalidStateChangeError(f"order {self.id}: {self.status} -> {status}")
        self.status = status
        self.updated_at = now

    def accept(self, now: datetime) -> None:
        self.change_status(OrderStatus.OPEN, now)

    def reject(self, reason: RejectReason, now: datetime) -> None:
        self.change_status(OrderStatus.REJECTED, now)
        self.reject_reason = reason

    def cancel(self, now: datetime) -> None:
        self.change_status(OrderStatus.CANCELLED, now)
        self.reserved_margin = ZERO

    def add_fill(self, quantity: Decimal, now: datetime) -> None:
        if quantity <= ZERO or quantity > self.remaining:
            raise InvalidStateChangeError(f"order {self.id}: cannot fill {quantity}")
        if quantity == self.remaining:
            self.change_status(OrderStatus.FILLED, now)
        elif self.status is not OrderStatus.PARTIALLY_FILLED:
            self.change_status(OrderStatus.PARTIALLY_FILLED, now)
        self.filled_quantity += quantity
        self.updated_at = now


@dataclass(slots=True)
class Position:
    id: UUID
    account_id: UUID
    instrument_id: int
    side: PositionSide
    opened_at: datetime
    changed_at: datetime
    """Time of the last fill. Outage recovery checks the position from the next minute on."""
    quantity: Decimal = ZERO
    entry_price: Decimal = ZERO
    leverage: Decimal = Decimal(1)
    """Average of the opening orders. The first fill replaces the starting value."""
    margin: Decimal = ZERO
    liquidation_price: Decimal = ZERO
    realized_pnl: Decimal = ZERO
    status: PositionStatus = PositionStatus.OPEN
    closed_at: datetime | None = None

    def finish(self, status: PositionStatus, now: datetime) -> None:
        if status not in POSITION_STATE_CHANGES[self.status]:
            raise InvalidStateChangeError(f"position {self.id}: {self.status} -> {status}")
        self.status = status
        self.closed_at = now
        self.quantity = ZERO
        self.margin = ZERO
        self.liquidation_price = ZERO


@dataclass(frozen=True, slots=True)
class Trade:
    id: UUID
    order_id: UUID
    position_id: UUID
    price: Decimal
    quantity: Decimal
    liquidity: Liquidity
    fee: Decimal
    realized_pnl: Decimal
    is_recovered: bool
    executed_at: datetime


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    account_id: UUID
    type: LedgerEntryType
    amount: Decimal
    balance_after: Decimal
    created_at: datetime
    trade_id: UUID | None = None
    position_id: UUID | None = None
    funding_time: datetime | None = None


@dataclass(slots=True)
class Changes:
    """Everything one operation did to an account, saved in a single transaction."""

    orders: dict[UUID, Order] = field(default_factory=dict)
    positions: dict[UUID, Position] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    ledger: list[LedgerEntry] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.orders or self.positions or self.trades or self.ledger)
