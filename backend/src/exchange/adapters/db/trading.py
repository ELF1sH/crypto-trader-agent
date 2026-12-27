from collections import defaultdict
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from exchange.adapters.db import mapping
from exchange.adapters.db.models import (
    AccountRow,
    EquitySnapshotRow,
    LedgerEntryRow,
    OrderRow,
    PositionRow,
    TradeRow,
)
from exchange.domain.entities import Order, Position
from exchange.domain.formulas import ZERO
from exchange.domain.trading_account import TradingAccount
from exchange.domain.types import (
    ACTIVE_ORDER_STATUSES,
    AccountStatus,
    LedgerEntryType,
    OrderAction,
    OrderStatus,
    OrderType,
    PositionSide,
    PositionStatus,
)
from exchange.services.ports import (
    EquitySnapshot,
    HeldPosition,
    IdFactory,
    PageKey,
    SavedLedgerEntry,
    SavedTrade,
)

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
LAST_FILL_AT = (
    select(func.max(TradeRow.executed_at))
    .where(TradeRow.position_id == PositionRow.id)
    .correlate(PositionRow)
    .scalar_subquery()
)


def _page[S: Select[*tuple[Any, ...]]](
    statement: S,
    time: InstrumentedAttribute[datetime],
    row_id: InstrumentedAttribute[UUID],
    after: PageKey | None,
    limit: int,
) -> S:
    """Newest first, continuing after the last row of the previous page."""
    if after is not None:
        statement = statement.where(tuple_(time, row_id) < after)
    return statement.order_by(time.desc(), row_id.desc()).limit(limit)


class SqlTradingRepository:
    def __init__(self, session: AsyncSession, new_id: IdFactory) -> None:
        self._session = session
        self._new_id = new_id

    # --- Trading accounts ------------------------------------------------------------------

    async def lock_trading_account(self, account_id: UUID) -> TradingAccount | None:
        row = await self._session.get(
            AccountRow, account_id, with_for_update=True, populate_existing=True
        )
        if row is None:
            return None
        (trading,) = await self._load([row])
        return trading

    async def read_trading_accounts(
        self, account_ids: Collection[UUID] | None = None
    ) -> list[TradingAccount]:
        statement = select(AccountRow).order_by(AccountRow.created_at)
        if account_ids is None:
            statement = statement.where(AccountRow.status == AccountStatus.ACTIVE)
        else:
            statement = statement.where(AccountRow.id.in_(account_ids))
        return await self._load(list(await self._session.scalars(statement)))

    async def _load(self, accounts: list[AccountRow]) -> list[TradingAccount]:
        ids = [account.id for account in accounts]
        positions: defaultdict[UUID, list[Position]] = defaultdict(list)
        orders: defaultdict[UUID, list[Order]] = defaultdict(list)
        for position, changed_at in await self._session.execute(
            select(PositionRow, LAST_FILL_AT)
            .where(PositionRow.account_id.in_(ids), PositionRow.status == PositionStatus.OPEN)
            .execution_options(populate_existing=True)
        ):
            positions[position.account_id].append(mapping.to_position(position, changed_at))
        for order in await self._session.scalars(
            select(OrderRow)
            .where(OrderRow.account_id.in_(ids), OrderRow.status.in_(ACTIVE_ORDER_STATUSES))
            .execution_options(populate_existing=True)
        ):
            orders[order.account_id].append(mapping.to_order(order))
        return [
            TradingAccount(
                mapping.to_account(account), positions[account.id], orders[account.id], self._new_id
            )
            for account in accounts
        ]

    async def save(self, trading: TradingAccount) -> None:
        """Each step is written before the next one, because later rows refer to earlier ones."""
        changes = trading.changes
        for position in changes.positions.values():
            row = await self._session.get(PositionRow, position.id)
            if row is None:
                row = PositionRow(id=position.id)
                self._session.add(row)
            mapping.fill_position(row, position)
        await self._session.flush()
        for order in changes.orders.values():
            await self._put_order(order)
        await self._session.flush()
        self._session.add_all([mapping.from_trade(trade) for trade in changes.trades])
        await self._session.flush()
        self._session.add_all([mapping.from_ledger_entry(entry) for entry in changes.ledger])
        account = await self._session.get_one(AccountRow, trading.account.id)
        mapping.fill_account(account, trading.account)
        await self._session.flush()

    # --- Orders ----------------------------------------------------------------------------

    async def _put_order(self, order: Order) -> None:
        row = await self._session.get(OrderRow, order.id)
        if row is None:
            row = OrderRow(id=order.id)
            self._session.add(row)
        mapping.fill_order(row, order)

    async def add_order(self, order: Order) -> None:
        await self.save_order(order)

    async def save_order(self, order: Order) -> None:
        await self._put_order(order)
        await self._session.flush()

    async def get_order(self, order_id: UUID) -> Order | None:
        row = await self._session.get(OrderRow, order_id, populate_existing=True)
        return mapping.to_order(row) if row else None

    async def find_order(self, account_id: UUID, client_order_id: str) -> Order | None:
        row = await self._session.scalar(
            select(OrderRow).where(
                OrderRow.account_id == account_id, OrderRow.client_order_id == client_order_id
            )
        )
        return mapping.to_order(row) if row else None

    async def pending_orders(self) -> list[Order]:
        rows = await self._session.scalars(
            select(OrderRow)
            .where(OrderRow.status == OrderStatus.PENDING)
            .order_by(OrderRow.created_at, OrderRow.id)
        )
        return [mapping.to_order(row) for row in rows]

    async def busy_account_ids(self) -> list[UUID]:
        with_positions = select(PositionRow.account_id).where(
            PositionRow.status == PositionStatus.OPEN
        )
        with_orders = select(OrderRow.account_id).where(OrderRow.status.in_(ACTIVE_ORDER_STATUSES))
        found = await self._session.scalars(with_positions.union(with_orders))
        return sorted(found)

    # --- Funding ---------------------------------------------------------------------------

    async def held_at(self, instrument_id: int, time: datetime) -> list[HeldPosition]:
        signed = case(
            (OrderRow.action == OrderAction.OPEN, TradeRow.quantity), else_=-TradeRow.quantity
        )
        quantity = (
            select(func.sum(signed))
            .join(OrderRow, OrderRow.id == TradeRow.order_id)
            .where(TradeRow.position_id == PositionRow.id, TradeRow.executed_at <= time)
            .correlate(PositionRow)
            .scalar_subquery()
        )
        rows = await self._session.execute(
            select(PositionRow, quantity).where(
                PositionRow.instrument_id == instrument_id,
                PositionRow.opened_at <= time,
                or_(PositionRow.closed_at.is_(None), PositionRow.closed_at > time),
            )
        )
        return [
            HeldPosition(mapping.to_position(row, None), held)
            for row, held in rows
            if held is not None and held > ZERO
        ]

    async def funding_charged(self, position_ids: Collection[UUID], time: datetime) -> set[UUID]:
        rows = await self._session.scalars(
            select(LedgerEntryRow.position_id).where(
                LedgerEntryRow.position_id.in_(position_ids),
                LedgerEntryRow.type == LedgerEntryType.FUNDING,
                LedgerEntryRow.funding_time == time,
            )
        )
        return {row for row in rows if row is not None}

    # --- Lists -----------------------------------------------------------------------------

    async def list_orders(
        self,
        account_id: UUID,
        *,
        limit: int,
        after: PageKey | None = None,
        statuses: Collection[OrderStatus] = (),
        types: Collection[OrderType] = (),
        side: PositionSide | None = None,
        ids: Collection[UUID] | None = None,
    ) -> list[Order]:
        conditions: list[ColumnElement[bool]] = [OrderRow.account_id == account_id]
        if statuses:
            conditions.append(OrderRow.status.in_(statuses))
        if types:
            conditions.append(OrderRow.type.in_(types))
        if side is not None:
            conditions.append(OrderRow.position_side == side)
        if ids is not None:
            conditions.append(OrderRow.id.in_(ids))
        statement = select(OrderRow).where(*conditions)
        rows = await self._session.scalars(
            _page(statement, OrderRow.created_at, OrderRow.id, after, limit)
        )
        return [mapping.to_order(row) for row in rows]

    async def list_positions(
        self,
        account_id: UUID,
        *,
        limit: int,
        after: PageKey | None = None,
        status: PositionStatus | None = None,
        ids: Collection[UUID] | None = None,
    ) -> list[Position]:
        conditions: list[ColumnElement[bool]] = [PositionRow.account_id == account_id]
        if status is not None:
            conditions.append(PositionRow.status == status)
        if ids is not None:
            conditions.append(PositionRow.id.in_(ids))
        statement = select(PositionRow, LAST_FILL_AT).where(*conditions)
        rows = await self._session.execute(
            _page(statement, PositionRow.opened_at, PositionRow.id, after, limit)
        )
        return [mapping.to_position(row, changed_at) for row, changed_at in rows]

    async def list_trades(
        self,
        account_id: UUID,
        *,
        limit: int,
        after: PageKey | None = None,
        order_id: UUID | None = None,
        ids: Collection[UUID] | None = None,
        recovered_since: datetime | None = None,
    ) -> list[SavedTrade]:
        conditions: list[ColumnElement[bool]] = [OrderRow.account_id == account_id]
        if order_id is not None:
            conditions.append(TradeRow.order_id == order_id)
        if ids is not None:
            conditions.append(TradeRow.id.in_(ids))
        if recovered_since is not None:
            conditions += [TradeRow.is_recovered.is_(True), TradeRow.executed_at >= recovered_since]
        statement = (
            select(TradeRow, OrderRow.position_side, OrderRow.action, OrderRow.type)
            .join(OrderRow, OrderRow.id == TradeRow.order_id)
            .where(*conditions)
        )
        rows = await self._session.execute(
            _page(statement, TradeRow.executed_at, TradeRow.id, after, limit)
        )
        return [
            SavedTrade(mapping.to_trade(row), side, action, order_type)
            for row, side, action, order_type in rows
        ]

    async def list_ledger(
        self, account_id: UUID, *, limit: int, after: int | None = None
    ) -> list[SavedLedgerEntry]:
        statement = select(LedgerEntryRow).where(LedgerEntryRow.account_id == account_id)
        if after is not None:
            statement = statement.where(LedgerEntryRow.id < after)
        rows = await self._session.scalars(
            statement.order_by(LedgerEntryRow.id.desc()).limit(limit)
        )
        return [SavedLedgerEntry(row.id, mapping.to_ledger_entry(row)) for row in rows]

    async def list_equity(
        self,
        account_id: UUID,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int | None,
        step: timedelta | None = None,
    ) -> list[EquitySnapshot]:
        statement = select(EquitySnapshotRow).where(EquitySnapshotRow.account_id == account_id)
        if start is not None:
            statement = statement.where(EquitySnapshotRow.time >= start)
        if end is not None:
            statement = statement.where(EquitySnapshotRow.time <= end)
        if step is not None:
            bucket = func.date_bin(step, EquitySnapshotRow.time, EPOCH)
            last_ones = (
                statement.with_only_columns(func.max(EquitySnapshotRow.time))
                .group_by(bucket)
                .scalar_subquery()
            )
            statement = statement.where(EquitySnapshotRow.time.in_(last_ones))
        newest_first = start is None and limit is not None
        order = EquitySnapshotRow.time.desc() if newest_first else EquitySnapshotRow.time
        rows = list(await self._session.scalars(statement.order_by(order).limit(limit)))
        if newest_first:
            rows.reverse()
        return [
            EquitySnapshot(row.account_id, row.time, row.balance, row.unrealized_pnl, row.equity)
            for row in rows
        ]

    async def ledger_totals(
        self, account_id: UUID, since: datetime
    ) -> dict[LedgerEntryType, Decimal]:
        rows = await self._session.execute(
            select(LedgerEntryRow.type, func.sum(LedgerEntryRow.amount))
            .where(LedgerEntryRow.account_id == account_id, LedgerEntryRow.created_at >= since)
            .group_by(LedgerEntryRow.type)
        )
        return {entry_type: total for entry_type, total in rows if total is not None}

    async def finished_results(self, account_id: UUID, since: datetime) -> list[Decimal]:
        rows = await self._session.scalars(
            select(func.sum(LedgerEntryRow.amount))
            .join(PositionRow, PositionRow.id == LedgerEntryRow.position_id)
            .where(
                PositionRow.account_id == account_id,
                PositionRow.status != PositionStatus.OPEN,
                PositionRow.opened_at >= since,
            )
            .group_by(PositionRow.id)
        )
        return [total for total in rows if total is not None]
