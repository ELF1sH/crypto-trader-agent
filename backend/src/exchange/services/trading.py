"""The engine's side of trading: new orders, live prices, funding and missed minutes.

Only this module changes the balances and positions of a trading account.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from exchange.domain.candles import MINUTE, Candle, Interval
from exchange.domain.errors import DomainError
from exchange.domain.market import Instrument, MarketSnapshot, MissedMinute, PriceBar
from exchange.domain.trading_account import LAST_MOMENT_OF_MINUTE, TradingAccount
from exchange.domain.types import OrderStatus, RejectReason
from exchange.services.events import RecoveryFinished, account_updates
from exchange.services.ports import Clock, FundingRate, Storage, Transaction

log = logging.getLogger(__name__)

TRADING_TASK = "trading"
FUNDING_TASK = "funding_charges"
BROKEN_RULE = "trading rule broken, nothing was saved for this account"
MICROSECOND = timedelta(microseconds=1)
BROKEN_ACCOUNT_PAUSE = timedelta(minutes=1)


async def save_changes(tx: Transaction, trading: TradingAccount) -> None:
    changes = trading.changes
    if not changes:
        return
    await tx.trading.save(trading)
    trades = [trade.id for trade in changes.trades]
    for event in account_updates(
        trading.account.id, list(changes.orders), list(changes.positions), trades
    ):
        await tx.events.publish(event)
    log.info(
        "account changed",
        extra={
            "account_id": str(trading.account.id),
            "order_ids": [str(order_id) for order_id in changes.orders],
            "trades": len(trades),
        },
    )


@dataclass(slots=True)
class Batch:
    """Accounts locked by one transaction. A broken one is left out, and the others go on."""

    loaded: dict[UUID, TradingAccount] = field(default_factory=dict)
    broken: set[UUID] = field(default_factory=set)

    @property
    def sound(self) -> list[TradingAccount]:
        return [t for account_id, t in self.loaded.items() if account_id not in self.broken]

    async def load(self, tx: Transaction, account_id: UUID) -> TradingAccount:
        if account_id not in self.loaded:
            trading = await tx.trading.lock_trading_account(account_id)
            if trading is None:
                raise LookupError(f"account {account_id} does not exist")
            self.loaded[account_id] = trading
        return self.loaded[account_id]


def _bar(candle: Candle) -> PriceBar:
    return PriceBar(open=candle.open, high=candle.high, low=candle.low)


class TradingService:
    def __init__(self, storage: Storage, clock: Clock, instrument: Instrument) -> None:
        self._storage = storage
        self._clock = clock
        self._instrument = instrument
        self._watched: dict[UUID, TradingAccount] = {}
        self._paused: dict[UUID, datetime] = {}

    # --- Watched accounts ------------------------------------------------------------------

    async def reload(self, account_ids: Iterable[UUID] | None = None) -> None:
        """Refresh the copies in memory. They only tell when to look; the database decides."""
        ids = None if account_ids is None else list(account_ids)
        async with self._storage.read() as tx:
            found = await tx.trading.read_trading_accounts(ids)
        if ids is None:
            self._watched.clear()
        for trading in found:
            self._watch(trading)

    def _watch(self, trading: TradingAccount) -> None:
        if trading.is_idle:
            self._watched.pop(trading.account.id, None)
        else:
            self._watched[trading.account.id] = trading

    # --- New orders ------------------------------------------------------------------------

    async def process_pending(self, market: MarketSnapshot) -> None:
        for order_id, account_id in await self._pending():
            if self._is_paused(account_id):
                continue
            try:
                async with self._storage.begin() as tx:
                    trading = await tx.trading.lock_trading_account(account_id)
                    order = await tx.trading.get_order(order_id)
                    if trading is None or order is None or order.status is not OrderStatus.PENDING:
                        continue  # It was cancelled in the meantime.
                    trading.submit(order, self._instrument, market, self._clock.now())
                    await save_changes(tx, trading)
            except DomainError:
                log.exception(BROKEN_RULE, extra={"account_id": str(account_id)})
                self._pause(account_id)
                continue
            self._watch(trading)

    async def reject_pending(self, reason: RejectReason) -> None:
        for order_id, account_id in await self._pending():
            async with self._storage.begin() as tx:
                trading = await tx.trading.lock_trading_account(account_id)
                order = await tx.trading.get_order(order_id)
                if trading and order and order.status is OrderStatus.PENDING:
                    trading.reject(order, reason, self._clock.now())
                    await save_changes(tx, trading)

    async def _pending(self) -> list[tuple[UUID, UUID]]:
        async with self._storage.read() as tx:
            return [
                (order.id, order.account_id)
                for order in await tx.trading.pending_orders()
                if order.instrument_id == self._instrument.id
            ]

    # --- Live prices -----------------------------------------------------------------------

    async def apply_market(self, market: MarketSnapshot) -> None:
        reached = [
            account_id
            for account_id, trading in self._watched.items()
            if trading.is_reached(self._instrument, market) and not self._is_paused(account_id)
        ]
        for account_id in reached:
            try:
                async with self._storage.begin() as tx:
                    trading = await tx.trading.lock_trading_account(account_id)
                    if trading is None:
                        continue
                    trading.on_market(self._instrument, market, self._clock.now())
                    await save_changes(tx, trading)
            except DomainError:
                log.exception(BROKEN_RULE, extra={"account_id": str(account_id)})
                self._pause(account_id)
                continue
            self._watch(trading)

    def _pause(self, account_id: UUID) -> None:
        """One broken account must not stop the others. Nothing of it was saved."""
        self._paused[account_id] = self._clock.now() + BROKEN_ACCOUNT_PAUSE

    def _is_paused(self, account_id: UUID) -> bool:
        until = self._paused.get(account_id)
        return until is not None and self._clock.now() < until

    # --- Funding ---------------------------------------------------------------------------

    async def charge_funding(self) -> None:
        """Charge every saved funding rate that has not been charged yet."""
        now = self._clock.now()
        batch = Batch()
        async with self._storage.begin() as tx:
            await self._charge_funding(tx, batch, now, now)
            for trading in batch.sound:
                await save_changes(tx, trading)
        for trading in batch.sound:
            self._watch(trading)

    async def _charge_funding(
        self, tx: Transaction, batch: Batch, until: datetime, now: datetime
    ) -> None:
        """Rates before `until`. Safe to repeat: the ledger shows what was charged."""
        instrument = self._instrument
        charged_until = await tx.market.checkpoint(instrument.id, FUNDING_TASK)
        if charged_until is None:
            await tx.market.save_checkpoint(instrument.id, FUNDING_TASK, until)
            return
        rates = await tx.market.funding_rates(
            instrument.id, start=charged_until + MICROSECOND, end=until - MICROSECOND, limit=1000
        )
        for rate in rates:
            mark_price = rate.mark_price or await self._mark_price_at(tx, rate.funding_time)
            if mark_price is None:
                log.warning(
                    "funding waits for a mark price", extra={"time": str(rate.funding_time)}
                )
                return
            await self._charge_rate(tx, batch, rate, mark_price, now)
            await tx.market.save_checkpoint(instrument.id, FUNDING_TASK, rate.funding_time)

    async def _charge_rate(
        self,
        tx: Transaction,
        batch: Batch,
        rate: FundingRate,
        mark_price: Decimal,
        now: datetime,
    ) -> None:
        held = await tx.trading.held_at(self._instrument.id, rate.funding_time)
        held.sort(key=lambda item: (item.position.account_id, item.position.id))
        charged = await tx.trading.funding_charged(
            [item.position.id for item in held], rate.funding_time
        )
        for item in held:
            position = item.position
            trading = await batch.load(tx, position.account_id)
            reset_at = trading.account.last_reset_at
            was_reset = reset_at is not None and reset_at > rate.funding_time
            if position.id in charged or was_reset or trading.account.id in batch.broken:
                continue
            current = trading.position(position.instrument_id, position.side)
            if current is not None and current.id == position.id:
                position = current
            try:
                trading.charge_funding(
                    position,
                    item.quantity,
                    rate.rate,
                    mark_price,
                    rate.funding_time,
                    self._instrument,
                    now,
                )
            except DomainError:
                log.exception(BROKEN_RULE, extra={"account_id": str(trading.account.id)})
                batch.broken.add(trading.account.id)

    async def _mark_price_at(self, tx: Transaction, time: datetime) -> Decimal | None:
        minute = await self._candle(tx, time, mark=True)
        return minute.open if minute else None

    # --- Missed minutes --------------------------------------------------------------------

    async def last_processed_minute(self, default: datetime) -> datetime:
        """Without a checkpoint this is the first start, so nothing was missed."""
        async with self._storage.begin() as tx:
            saved = await tx.market.checkpoint(self._instrument.id, TRADING_TASK)
            if saved is None:
                await tx.market.save_checkpoint(self._instrument.id, TRADING_TASK, default)
                await tx.market.save_checkpoint(self._instrument.id, FUNDING_TASK, default + MINUTE)
            return saved or default

    async def finish_minute(self, minute: datetime) -> None:
        """Remember that live prices covered this whole minute."""
        async with self._storage.begin() as tx:
            await tx.market.save_checkpoint(self._instrument.id, TRADING_TASK, minute)

    async def skip_if_idle(self, last: datetime) -> bool:
        """With no open positions and no waiting orders, there is nothing to replay."""
        batch = Batch()
        async with self._storage.begin() as tx:
            if await tx.trading.busy_account_ids():
                return False
            await self._charge_funding(tx, batch, last + MINUTE, self._clock.now())
            for trading in batch.sound:
                await save_changes(tx, trading)
            await tx.market.save_checkpoint(self._instrument.id, TRADING_TASK, last)
        return True

    async def replay_minute(self, minute: datetime) -> set[UUID]:
        """Apply one missed minute to every account, together with its checkpoint.

        Returns the accounts that got recovered trades.
        """
        recovered: set[UUID] = set()
        batch = Batch()
        async with self._storage.begin() as tx:
            now = minute + LAST_MOMENT_OF_MINUTE
            for account_id in await tx.trading.busy_account_ids():
                await batch.load(tx, account_id)
            await self._charge_funding(tx, batch, minute + MINUTE, now)
            last = await self._candle(tx, minute, mark=False)
            mark = await self._candle(tx, minute, mark=True)
            if last is None or mark is None:
                log.warning("a missed minute has no candles", extra={"minute": str(minute)})
            for trading in batch.sound:
                if last is not None and mark is not None:
                    missed = MissedMinute(minute, last=_bar(last), mark=_bar(mark))
                    try:
                        trading.replay_minute(self._instrument, missed)
                    except DomainError:
                        log.exception(BROKEN_RULE, extra={"account_id": str(trading.account.id)})
                        continue
                if trading.changes.trades:
                    recovered.add(trading.account.id)
                await save_changes(tx, trading)
            await tx.market.save_checkpoint(self._instrument.id, TRADING_TASK, minute)
        return recovered

    async def announce_recovery(self, account_ids: Iterable[UUID], since: datetime) -> None:
        async with self._storage.begin() as tx:
            for account_id in account_ids:
                await tx.events.publish(RecoveryFinished(account_id, since))

    async def _candle(self, tx: Transaction, minute: datetime, *, mark: bool) -> Candle | None:
        found = await tx.market.candles(
            self._instrument.id, Interval.M1, mark=mark, start=minute, end=minute, limit=1
        )
        return found[0] if found else None
