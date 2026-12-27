"""Values shared by every part of the trading rules."""

from enum import StrEnum


class AccountStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"


class PositionSide(StrEnum):
    LONG = "long"
    SHORT = "short"


class OrderAction(StrEnum):
    OPEN = "open"
    CLOSE = "close"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    LIQUIDATION = "liquidation"


class OrderStatus(StrEnum):
    PENDING = "pending"
    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class PositionStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    LIQUIDATED = "liquidated"


class Liquidity(StrEnum):
    MAKER = "maker"
    TAKER = "taker"


class LedgerEntryType(StrEnum):
    DEPOSIT = "deposit"
    FEE = "fee"
    REALIZED_PNL = "realized_pnl"
    FUNDING = "funding"
    RESET = "reset"


class RejectReason(StrEnum):
    INSUFFICIENT_BALANCE = "insufficient_balance"
    NO_OPEN_POSITION = "no_open_position"
    TRIGGER_ALREADY_REACHED = "trigger_already_reached"
    PRICES_STALE = "prices_stale"
    ENGINE_OFFLINE = "engine_offline"


ACTIVE_ORDER_STATUSES = frozenset({OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED})
UNFINISHED_ORDER_STATUSES = ACTIVE_ORDER_STATUSES | {OrderStatus.PENDING}
