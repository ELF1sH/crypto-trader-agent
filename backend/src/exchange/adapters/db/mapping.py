"""Translation between table rows and domain objects."""

from datetime import datetime

from exchange.adapters.db.models import (
    AccountRow,
    ApiKeyRow,
    InstrumentRow,
    LedgerEntryRow,
    OrderRow,
    PositionRow,
    TradeRow,
)
from exchange.domain.entities import Account, LedgerEntry, Order, Position, Trade
from exchange.domain.market import Instrument
from exchange.domain.types import RejectReason
from exchange.services.ports import ApiKey


def to_account(row: AccountRow) -> Account:
    return Account(
        id=row.id,
        name=row.name,
        status=row.status,
        leverage=row.leverage,
        starting_balance=row.starting_balance,
        balance=row.balance,
        last_reset_at=row.last_reset_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def fill_account(row: AccountRow, account: Account) -> None:
    row.name = account.name
    row.status = account.status
    row.leverage = account.leverage
    row.starting_balance = account.starting_balance
    row.balance = account.balance
    row.last_reset_at = account.last_reset_at
    row.created_at = account.created_at
    row.updated_at = account.updated_at


def to_order(row: OrderRow) -> Order:
    return Order(
        id=row.id,
        account_id=row.account_id,
        instrument_id=row.instrument_id,
        position_id=row.position_id,
        client_order_id=row.client_order_id,
        position_side=row.position_side,
        action=row.action,
        type=row.type,
        status=row.status,
        quantity=row.quantity,
        filled_quantity=row.filled_quantity,
        limit_price=row.limit_price,
        trigger_price=row.trigger_price,
        reserved_margin=row.reserved_margin,
        reject_reason=RejectReason(row.reject_reason) if row.reject_reason else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def fill_order(row: OrderRow, order: Order) -> None:
    row.account_id = order.account_id
    row.instrument_id = order.instrument_id
    row.position_id = order.position_id
    row.client_order_id = order.client_order_id
    row.position_side = order.position_side
    row.action = order.action
    row.type = order.type
    row.status = order.status
    row.quantity = order.quantity
    row.filled_quantity = order.filled_quantity
    row.limit_price = order.limit_price
    row.trigger_price = order.trigger_price
    row.reserved_margin = order.reserved_margin
    row.reject_reason = order.reject_reason
    row.created_at = order.created_at
    row.updated_at = order.updated_at


def to_position(row: PositionRow, changed_at: datetime | None) -> Position:
    return Position(
        id=row.id,
        account_id=row.account_id,
        instrument_id=row.instrument_id,
        side=row.side,
        status=row.status,
        quantity=row.quantity,
        entry_price=row.entry_price,
        leverage=row.leverage,
        margin=row.margin,
        liquidation_price=row.liquidation_price,
        realized_pnl=row.realized_pnl,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
        changed_at=changed_at or row.opened_at,
    )


def fill_position(row: PositionRow, position: Position) -> None:
    row.account_id = position.account_id
    row.instrument_id = position.instrument_id
    row.side = position.side
    row.status = position.status
    row.quantity = position.quantity
    row.entry_price = position.entry_price
    row.leverage = position.leverage
    row.margin = position.margin
    row.liquidation_price = position.liquidation_price
    row.realized_pnl = position.realized_pnl
    row.opened_at = position.opened_at
    row.closed_at = position.closed_at


def to_trade(row: TradeRow) -> Trade:
    return Trade(
        id=row.id,
        order_id=row.order_id,
        position_id=row.position_id,
        price=row.price,
        quantity=row.quantity,
        liquidity=row.liquidity,
        fee=row.fee,
        realized_pnl=row.realized_pnl,
        is_recovered=row.is_recovered,
        executed_at=row.executed_at,
    )


def from_trade(trade: Trade) -> TradeRow:
    return TradeRow(
        id=trade.id,
        order_id=trade.order_id,
        position_id=trade.position_id,
        price=trade.price,
        quantity=trade.quantity,
        liquidity=trade.liquidity,
        fee=trade.fee,
        realized_pnl=trade.realized_pnl,
        is_recovered=trade.is_recovered,
        executed_at=trade.executed_at,
    )


def to_ledger_entry(row: LedgerEntryRow) -> LedgerEntry:
    return LedgerEntry(
        account_id=row.account_id,
        type=row.type,
        amount=row.amount,
        balance_after=row.balance_after,
        created_at=row.created_at,
        trade_id=row.trade_id,
        position_id=row.position_id,
        funding_time=row.funding_time,
    )


def from_ledger_entry(entry: LedgerEntry) -> LedgerEntryRow:
    return LedgerEntryRow(
        account_id=entry.account_id,
        type=entry.type,
        amount=entry.amount,
        balance_after=entry.balance_after,
        created_at=entry.created_at,
        trade_id=entry.trade_id,
        position_id=entry.position_id,
        funding_time=entry.funding_time,
    )


def to_api_key(row: ApiKeyRow) -> ApiKey:
    return ApiKey(
        id=row.id,
        account_id=row.account_id,
        name=row.name,
        prefix=row.key_prefix,
        key_hash=row.key_hash,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
    )


def to_instrument(row: InstrumentRow) -> Instrument:
    return Instrument(
        id=row.id,
        symbol=row.symbol,
        price_step=row.price_step,
        quantity_step=row.quantity_step,
        min_order_value=row.min_order_value,
        max_leverage=row.max_leverage,
        maker_fee_rate=row.maker_fee_rate,
        taker_fee_rate=row.taker_fee_rate,
        maintenance_margin_rate=row.maintenance_margin_rate,
        is_active=row.is_active,
    )
