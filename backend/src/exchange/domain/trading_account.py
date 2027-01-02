"""One account with its open positions and unfinished orders, and everything that can happen to it.

The caller loads the account while holding its lock, calls one operation, and saves `changes`.
"""

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from exchange.domain import formulas
from exchange.domain.entities import Account, Changes, LedgerEntry, Order, Position, Trade
from exchange.domain.errors import InvariantError
from exchange.domain.formulas import ZERO
from exchange.domain.market import (
    Fill,
    Instrument,
    MarketSnapshot,
    MissedMinute,
    PriceRange,
    is_buy,
    quantity_within_limit,
    take_from_book,
)
from exchange.domain.types import (
    LedgerEntryType,
    Liquidity,
    OrderAction,
    OrderStatus,
    OrderType,
    PositionSide,
    PositionStatus,
    RejectReason,
)

LAST_MOMENT_OF_MINUTE = timedelta(seconds=59, milliseconds=999)


def is_trigger_reached(order: Order, prices: PriceRange) -> bool:
    if order.trigger_price is None:
        return False
    fires_below = (order.type is OrderType.STOP_LOSS) == (order.position_side is PositionSide.LONG)
    if fires_below:
        return prices.low <= order.trigger_price
    return prices.high >= order.trigger_price


def is_liquidation_reached(position: Position, prices: PriceRange) -> bool:
    if position.liquidation_price <= ZERO:
        return False
    if position.side is PositionSide.LONG:
        return prices.low <= position.liquidation_price
    return prices.high >= position.liquidation_price


class TradingAccount:
    def __init__(
        self,
        account: Account,
        positions: Iterable[Position],
        orders: Iterable[Order],
        new_id: Callable[[], UUID],
    ) -> None:
        self.account = account
        self._positions = {(p.instrument_id, p.side): p for p in positions}
        self._orders = {order.id: order for order in orders}
        self._new_id = new_id
        self.changes = Changes()

    # --- State -----------------------------------------------------------------------------

    @property
    def positions(self) -> list[Position]:
        return list(self._positions.values())

    @property
    def orders(self) -> list[Order]:
        return list(self._orders.values())

    @property
    def free_balance(self) -> Decimal:
        return self.account.balance - self.margin_in_use - self.reserved_margin

    def position(self, instrument_id: int, side: PositionSide) -> Position | None:
        return self._positions.get((instrument_id, side))

    @property
    def is_idle(self) -> bool:
        """No open positions and no accepted orders, so prices cannot affect it."""
        return not self._positions and not any(o.is_active for o in self._orders.values())

    def is_reached(self, instrument: Instrument, market: MarketSnapshot) -> bool:
        """Whether `on_market` would change something. Reads only, so it needs no lock."""
        if any(
            is_liquidation_reached(p, market.mark_range) for p in self._open_positions(instrument)
        ):
            return True
        for order in self._orders.values():
            if not order.is_active or order.instrument_id != instrument.id:
                continue
            if order.limit_price is not None:
                buy = is_buy(order.position_side, order.action)
                if quantity_within_limit(market.book, order.limit_price, buy=buy) > ZERO:
                    return True
            elif order.status is OrderStatus.PARTIALLY_FILLED or is_trigger_reached(
                order, market.last_range
            ):
                return True
        return False

    def unrealized_pnl(self, mark_price: Decimal | None) -> Decimal:
        """Counts as zero while no mark price is known."""
        if mark_price is None:
            return ZERO
        return sum(
            (
                formulas.profit(p.side, p.entry_price, mark_price, p.quantity)
                for p in self._positions.values()
            ),
            ZERO,
        )

    @property
    def margin_in_use(self) -> Decimal:
        return sum((p.margin for p in self._positions.values()), ZERO)

    @property
    def reserved_margin(self) -> Decimal:
        return sum((o.reserved_margin for o in self._orders.values()), ZERO)

    # --- Operations ------------------------------------------------------------------------

    def submit(
        self, order: Order, instrument: Instrument, market: MarketSnapshot, now: datetime
    ) -> None:
        """Check a pending order and accept, fill or reject it."""
        self._orders[order.id] = order
        if order.action is OrderAction.OPEN:
            self._submit_open(order, instrument, market, now)
        else:
            self._submit_close(order, instrument, market, now)
        self._check()

    def reject(self, order: Order, reason: RejectReason, now: datetime) -> None:
        order.reject(reason, now)
        self._touch(order)

    def on_market(self, instrument: Instrument, market: MarketSnapshot, now: datetime) -> None:
        """Apply everything the live prices have reached."""
        self._trigger_live(OrderType.STOP_LOSS, instrument, market, now)
        for position in self._open_positions(instrument):
            if is_liquidation_reached(position, market.mark_range):
                self._liquidate(position, now, recovered=False)
        self._trigger_live(OrderType.TAKE_PROFIT, instrument, market, now)
        for order in self._active_orders(instrument, OrderType.LIMIT):
            self._fill_waiting_limit(order, instrument, market, now)
        self._check()

    def replay_minute(self, instrument: Instrument, minute: MissedMinute) -> None:
        """Apply everything a missed minute reached, in the order of the recovery rules."""
        now = minute.open_time + LAST_MOMENT_OF_MINUTE
        last = PriceRange(minute.last.low, minute.last.high)
        mark = PriceRange(minute.mark.low, minute.mark.high)

        self._replay_trigger(OrderType.STOP_LOSS, instrument, minute, last, now)
        for position in self._open_positions(instrument):
            if position.changed_at < minute.open_time and is_liquidation_reached(position, mark):
                self._liquidate(position, now, recovered=True)
        self._replay_trigger(OrderType.TAKE_PROFIT, instrument, minute, last, now)
        for order in self._active_orders(instrument, OrderType.LIMIT, before=minute.open_time):
            self._replay_limit(order, instrument, last, now)
        self._check()

    def charge_funding(
        self,
        position: Position,
        quantity: Decimal,
        rate: Decimal,
        mark_price: Decimal,
        funding_time: datetime,
        instrument: Instrument,
        now: datetime,
    ) -> None:
        """Charge or pay funding for the quantity held at the funding time.

        The position may have been closed since. Then only the free balance can pay.
        """
        amount = formulas.funding_amount(position.side, mark_price, quantity, rate)
        if amount < ZERO:
            owed = -amount
            from_balance = min(owed, self.free_balance)
            from_margin = min(owed - from_balance, position.margin)
            amount = -(from_balance + from_margin)
            if from_margin > ZERO:
                position.margin -= from_margin
                self._update_liquidation_price(position, instrument)
                self.changes.positions[position.id] = position
        self._book(
            LedgerEntryType.FUNDING,
            amount,
            now,
            position_id=position.id,
            funding_time=funding_time,
        )
        self._check()

    # --- New orders ------------------------------------------------------------------------

    def _submit_open(
        self, order: Order, instrument: Instrument, market: MarketSnapshot, now: datetime
    ) -> None:
        buy = is_buy(order.position_side, order.action)
        fills = take_from_book(market.book, order.quantity, buy=buy, limit_price=order.limit_price)
        if order.type is OrderType.MARKET and not fills:
            self.reject(order, RejectReason.PRICES_STALE, now)
            return

        reserve = ZERO
        if order.type is OrderType.LIMIT:
            waiting = order.quantity - sum((f.quantity for f in fills), ZERO)
            reserve = self._reserve(order, waiting, instrument)
        cost = sum((sum(self._open_cost(order, fill, instrument)) for fill in fills), ZERO)
        if cost + reserve > self.free_balance:
            self.reject(order, RejectReason.INSUFFICIENT_BALANCE, now)
            return

        order.accept(now)
        for fill in fills:
            margin, fee = self._open_cost(order, fill, instrument)
            self._open(order, fill, margin, fee, instrument, now, recovered=False)
        if order.is_active:
            if order.type is OrderType.LIMIT:
                order.reserved_margin = reserve
            else:
                order.cancel(now)
        self._touch(order)

    def _submit_close(
        self, order: Order, instrument: Instrument, market: MarketSnapshot, now: datetime
    ) -> None:
        position = self.position(order.instrument_id, order.position_side)
        if position is None:
            self.reject(order, RejectReason.NO_OPEN_POSITION, now)
            return
        current = PriceRange(market.last_price, market.last_price)
        if is_trigger_reached(order, current):
            self.reject(order, RejectReason.TRIGGER_ALREADY_REACHED, now)
            return
        if order.type is OrderType.MARKET and not self._closing_side(order, market):
            self.reject(order, RejectReason.PRICES_STALE, now)
            return

        order.accept(now)
        order.position_id = position.id
        self._touch(order)
        if order.type in (OrderType.MARKET, OrderType.LIMIT):
            self._close_through_book(order, position, instrument, market, now)
        if order.type is OrderType.MARKET and order.is_active:
            order.cancel(now)

    @staticmethod
    def _closing_side(order: Order, market: MarketSnapshot) -> bool:
        buy = is_buy(order.position_side, order.action)
        return bool(market.book.asks if buy else market.book.bids)

    # --- Live prices -----------------------------------------------------------------------

    def _trigger_live(
        self, order_type: OrderType, instrument: Instrument, market: MarketSnapshot, now: datetime
    ) -> None:
        for order in self._active_orders(instrument, order_type):
            # A partly filled one was triggered before, and continues without its trigger.
            started = order.status is OrderStatus.PARTIALLY_FILLED
            if order.is_active and (started or is_trigger_reached(order, market.last_range)):
                position = self._position_of(order)
                self._close_through_book(order, position, instrument, market, now)

    def _close_through_book(
        self,
        order: Order,
        position: Position,
        instrument: Instrument,
        market: MarketSnapshot,
        now: datetime,
    ) -> None:
        fills = take_from_book(
            market.book,
            min(order.remaining, position.quantity),
            buy=is_buy(order.position_side, order.action),
            limit_price=order.limit_price,
        )
        if fills:
            self._close(order, position, fills, instrument, now, recovered=False)

    def _fill_waiting_limit(
        self, order: Order, instrument: Instrument, market: MarketSnapshot, now: datetime
    ) -> None:
        if not order.is_active or order.limit_price is None:
            return
        buy = is_buy(order.position_side, order.action)
        shown = quantity_within_limit(market.book, order.limit_price, buy=buy)
        self._fill_limit_as_maker(order, shown, instrument, now, recovered=False)

    def _fill_limit_as_maker(
        self,
        order: Order,
        available: Decimal,
        instrument: Instrument,
        now: datetime,
        *,
        recovered: bool,
    ) -> None:
        if order.limit_price is None:
            raise InvariantError(f"limit order {order.id} has no price")
        quantity = min(order.remaining, available)
        if order.action is OrderAction.CLOSE:
            position = self._position_of(order)
            quantity = min(quantity, position.quantity)
            if quantity > ZERO:
                fill = Fill(order.limit_price, quantity, Liquidity.MAKER)
                self._close(order, position, [fill], instrument, now, recovered=recovered)
            return
        if quantity <= ZERO:
            return
        fill = Fill(order.limit_price, quantity, Liquidity.MAKER)
        reserve = self._reserve(order, order.remaining - quantity, instrument)
        released = order.reserved_margin - reserve
        order.reserved_margin = reserve
        # The released money becomes margin and fee exactly, so rounding cannot overdraw.
        fee = formulas.trade_fee(fill.price, fill.quantity, instrument.maker_fee_rate)
        self._open(order, fill, released - fee, fee, instrument, now, recovered=recovered)

    # --- Missed minutes --------------------------------------------------------------------

    def _replay_trigger(
        self,
        order_type: OrderType,
        instrument: Instrument,
        minute: MissedMinute,
        prices: PriceRange,
        now: datetime,
    ) -> None:
        for order in self._active_orders(instrument, order_type, before=minute.open_time):
            if not order.is_active or order.trigger_price is None:
                continue
            if order.status is OrderStatus.PARTIALLY_FILLED:
                price = minute.last.open
            elif not is_trigger_reached(order, prices):
                continue
            elif order_type is OrderType.TAKE_PROFIT:
                price = order.trigger_price
            elif order.position_side is PositionSide.LONG:
                price = min(order.trigger_price, minute.last.open)
            else:
                price = max(order.trigger_price, minute.last.open)
            position = self._position_of(order)
            fill = Fill(price, min(order.remaining, position.quantity), Liquidity.TAKER)
            self._close(order, position, [fill], instrument, now, recovered=True)

    def _replay_limit(
        self, order: Order, instrument: Instrument, prices: PriceRange, now: datetime
    ) -> None:
        if not order.is_active or order.limit_price is None:
            return
        buy = is_buy(order.position_side, order.action)
        reached = prices.low <= order.limit_price if buy else prices.high >= order.limit_price
        if reached:
            self._fill_limit_as_maker(order, order.remaining, instrument, now, recovered=True)

    # --- Changing positions ----------------------------------------------------------------

    def _open_cost(
        self, order: Order, fill: Fill, instrument: Instrument
    ) -> tuple[Decimal, Decimal]:
        margin = formulas.initial_margin(fill.price, fill.quantity, self._leverage_of(order))
        fee = formulas.trade_fee(fill.price, fill.quantity, instrument.fee_rate(fill.liquidity))
        return margin, fee

    def _open(
        self,
        order: Order,
        fill: Fill,
        margin: Decimal,
        fee: Decimal,
        instrument: Instrument,
        now: datetime,
        *,
        recovered: bool,
    ) -> None:
        position = self.position(order.instrument_id, order.position_side)
        if position is None:
            position = Position(
                id=self._new_id(),
                account_id=self.account.id,
                instrument_id=order.instrument_id,
                side=order.position_side,
                opened_at=now,
                changed_at=now,
            )
            self._positions[order.instrument_id, order.position_side] = position
        position.leverage = formulas.average_leverage(
            position.leverage,
            position.entry_price * position.quantity,
            self._leverage_of(order),
            fill.price * fill.quantity,
        )
        position.entry_price = formulas.average_entry_price(
            position.entry_price, position.quantity, fill.price, fill.quantity
        )
        position.quantity += fill.quantity
        position.margin += margin
        position.changed_at = now
        self._update_liquidation_price(position, instrument)
        self.changes.positions[position.id] = position

        order.position_id = position.id
        order.add_fill(fill.quantity, now)
        self._touch(order)
        trade = self._record_trade(order, position, fill, fee, ZERO, now, recovered=recovered)
        self._book(LedgerEntryType.FEE, -fee, now, position_id=position.id, trade_id=trade.id)

    def _close(
        self,
        order: Order,
        position: Position,
        fills: list[Fill],
        instrument: Instrument,
        now: datetime,
        *,
        recovered: bool,
    ) -> None:
        results = [
            (
                fill,
                formulas.profit(position.side, position.entry_price, fill.price, fill.quantity),
                formulas.trade_fee(fill.price, fill.quantity, instrument.fee_rate(fill.liquidity)),
            )
            for fill in fills
        ]
        quantity = sum((fill.quantity for fill in fills), ZERO)
        freed = formulas.freed_margin(position.margin, position.quantity, quantity)
        net = sum((pnl - fee for _, pnl, fee in results), ZERO)
        if net < -freed:
            # A loss cannot exceed the margin, so the position is liquidated instead.
            self._liquidate(position, now, recovered=recovered)
            return

        for fill, pnl, fee in results:
            order.add_fill(fill.quantity, now)
            trade = self._record_trade(order, position, fill, fee, pnl, now, recovered=recovered)
            position.realized_pnl += pnl
            for entry_type, amount in (
                (LedgerEntryType.REALIZED_PNL, pnl),
                (LedgerEntryType.FEE, -fee),
            ):
                self._book(entry_type, amount, now, position_id=position.id, trade_id=trade.id)
        self._touch(order)

        position.quantity -= quantity
        position.margin -= freed
        position.changed_at = now
        self.changes.positions[position.id] = position
        if position.quantity == ZERO:
            self._finish(position, PositionStatus.CLOSED, now)
        else:
            self._update_liquidation_price(position, instrument)

    def _liquidate(self, position: Position, now: datetime, *, recovered: bool) -> None:
        price = formulas.bankruptcy_price(
            position.side, position.entry_price, position.quantity, position.margin
        )
        order = Order(
            id=self._new_id(),
            account_id=self.account.id,
            instrument_id=position.instrument_id,
            position_side=position.side,
            action=OrderAction.CLOSE,
            type=OrderType.LIQUIDATION,
            quantity=position.quantity,
            filled_quantity=position.quantity,
            status=OrderStatus.FILLED,
            position_id=position.id,
            created_at=now,
            updated_at=now,
        )
        self._touch(order)
        loss = -position.margin
        fill = Fill(price, position.quantity, Liquidity.TAKER)
        trade = self._record_trade(order, position, fill, ZERO, loss, now, recovered=recovered)
        position.realized_pnl += loss
        self._book(
            LedgerEntryType.REALIZED_PNL, loss, now, position_id=position.id, trade_id=trade.id
        )
        self._finish(position, PositionStatus.LIQUIDATED, now)

    def _finish(self, position: Position, status: PositionStatus, now: datetime) -> None:
        position.finish(status, now)
        self.changes.positions[position.id] = position
        del self._positions[position.instrument_id, position.side]
        for order in self._orders.values():
            if (
                order.is_active
                and order.action is OrderAction.CLOSE
                and order.instrument_id == position.instrument_id
                and order.position_side is position.side
            ):
                order.cancel(now)
                self._touch(order)

    # --- Helpers ---------------------------------------------------------------------------

    def _active_orders(
        self, instrument: Instrument, order_type: OrderType, before: datetime | None = None
    ) -> list[Order]:
        """Oldest first. Callers check again that an order is still active before using it."""
        found = [
            order
            for order in self._orders.values()
            if order.is_active
            and order.type is order_type
            and order.instrument_id == instrument.id
            and (before is None or order.created_at < before)
        ]
        return sorted(found, key=lambda order: (order.created_at, order.id))

    def _open_positions(self, instrument: Instrument) -> list[Position]:
        return [p for p in self._positions.values() if p.instrument_id == instrument.id]

    def _position_of(self, order: Order) -> Position:
        position = self.position(order.instrument_id, order.position_side)
        if position is None:
            raise InvariantError(f"closing order {order.id} is active without a position")
        return position

    @staticmethod
    def _leverage_of(order: Order) -> int:
        if order.leverage is None:
            raise InvariantError(f"opening order {order.id} has no leverage")
        return order.leverage

    def _reserve(self, order: Order, waiting: Decimal, instrument: Instrument) -> Decimal:
        if order.limit_price is None:
            raise InvariantError(f"limit order {order.id} has no price")
        return formulas.limit_order_reserve(
            order.limit_price, waiting, self._leverage_of(order), instrument.maker_fee_rate
        )

    def _update_liquidation_price(self, position: Position, instrument: Instrument) -> None:
        position.liquidation_price = formulas.liquidation_price(
            position.side,
            position.entry_price,
            position.quantity,
            position.margin,
            instrument.maintenance_margin_rate,
            instrument.price_step,
        )

    def _touch(self, order: Order) -> None:
        self.changes.orders[order.id] = order

    def _record_trade(
        self,
        order: Order,
        position: Position,
        fill: Fill,
        fee: Decimal,
        realized_pnl: Decimal,
        now: datetime,
        *,
        recovered: bool,
    ) -> Trade:
        trade = Trade(
            id=self._new_id(),
            order_id=order.id,
            position_id=position.id,
            price=fill.price,
            quantity=fill.quantity,
            liquidity=fill.liquidity,
            fee=fee,
            realized_pnl=realized_pnl,
            is_recovered=recovered,
            executed_at=now,
        )
        self.changes.trades.append(trade)
        return trade

    def _book(
        self,
        entry_type: LedgerEntryType,
        amount: Decimal,
        now: datetime,
        *,
        position_id: UUID,
        trade_id: UUID | None = None,
        funding_time: datetime | None = None,
    ) -> None:
        """The only place where trading changes a balance. It always leaves a ledger entry."""
        self.account.balance += amount
        self.account.updated_at = now
        self.changes.ledger.append(
            LedgerEntry(
                account_id=self.account.id,
                type=entry_type,
                amount=amount,
                balance_after=self.account.balance,
                created_at=now,
                trade_id=trade_id,
                position_id=position_id,
                funding_time=funding_time,
            )
        )

    def _check(self) -> None:
        if self.free_balance < ZERO:
            raise InvariantError(f"account {self.account.id}: free balance is negative")
        if any(p.margin < ZERO or p.quantity <= ZERO for p in self._positions.values()):
            raise InvariantError(f"account {self.account.id}: a position is invalid")
