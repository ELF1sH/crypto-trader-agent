"""Creating and managing accounts and their API keys."""

import hashlib
import hmac
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from exchange.domain.candles import Interval
from exchange.domain.entities import Account, LedgerEntry
from exchange.domain.formulas import to_amount
from exchange.domain.trading_account import TradingAccount
from exchange.domain.types import AccountStatus, LedgerEntryType
from exchange.services.errors import (
    AccountClosedError,
    AccountNotEmptyError,
    InvalidApiKeyError,
    NameTakenError,
    NotFoundError,
)
from exchange.services.events import AccountUpdated
from exchange.services.live import LiveMarket
from exchange.services.ports import (
    ApiKey,
    Clock,
    IdFactory,
    SeriesName,
    Storage,
    Transaction,
)

KEY_PATTERN = re.compile(r"(ex_[0-9a-f]{16})_[A-Za-z0-9_-]{43}")
KEY_USE_PRECISION = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is asking. An account key reaches only its own account."""

    account_id: UUID | None
    key_id: UUID | None = None

    @property
    def is_admin(self) -> bool:
        return self.account_id is None

    def can_access(self, account_id: UUID) -> bool:
        return self.is_admin or self.account_id == account_id


@dataclass(frozen=True, slots=True)
class AccountSummary:
    account: Account
    margin_in_use: Decimal
    reserved_margin: Decimal
    free_balance: Decimal
    unrealized_pnl: Decimal
    equity: Decimal
    total_return: Decimal


def _hash(key: str) -> str:
    # The key is 256 random bits, so a fast hash is safe here. Passwords would need a slow one.
    return hashlib.sha256(key.encode()).hexdigest()


async def latest_mark_price(tx: Transaction, instrument_id: int) -> Decimal | None:
    """The close of the newest saved mark price candle."""
    bounds = await tx.market.bounds(SeriesName.MARK_CANDLES, instrument_id)
    if bounds is None:
        return None
    candles = await tx.market.candles(
        instrument_id, Interval.M1, mark=True, start=bounds[1], end=bounds[1], limit=1
    )
    return candles[0].close if candles else None


class AccountService:
    def __init__(
        self,
        storage: Storage,
        clock: Clock,
        new_id: IdFactory,
        live: LiveMarket,
        instrument_id: int,
        admin_key: str,
    ) -> None:
        self._storage = storage
        self._clock = clock
        self._new_id = new_id
        self._live = live
        self._instrument_id = instrument_id
        self._admin_key_hash = _hash(admin_key)

    # --- Keys ------------------------------------------------------------------------------

    async def authenticate(self, key: str | None) -> Principal:
        refused = InvalidApiKeyError("The API key is missing, wrong or revoked.")
        if not key:
            raise refused
        found_hash = _hash(key)
        if hmac.compare_digest(found_hash, self._admin_key_hash):
            return Principal(account_id=None)
        match = KEY_PATTERN.fullmatch(key)
        if match is None:
            raise refused
        async with self._storage.read() as tx:
            saved = await tx.accounts.find_key(match[1])
        if (
            saved is None
            or saved.revoked_at is not None
            or not hmac.compare_digest(found_hash, saved.key_hash)
        ):
            raise refused
        now = self._clock.now()
        if saved.last_used_at is None or now - saved.last_used_at >= KEY_USE_PRECISION:
            async with self._storage.begin() as tx:
                await tx.accounts.mark_key_used(saved.id, now)
        return Principal(account_id=saved.account_id, key_id=saved.id)

    async def create_key(self, account_id: UUID, name: str) -> tuple[ApiKey, str]:
        """The full key is returned here and never again. Only its hash is saved."""
        prefix = f"ex_{secrets.token_hex(8)}"
        full = f"{prefix}_{secrets.token_urlsafe(32)}"
        async with self._storage.begin() as tx:
            await self._lock_active(tx, account_id)
            key = ApiKey(
                id=self._new_id(),
                account_id=account_id,
                name=name,
                prefix=prefix,
                key_hash=_hash(full),
                created_at=self._clock.now(),
            )
            await tx.accounts.add_key(key)
        return key, full

    async def list_keys(self, account_id: UUID) -> list[ApiKey]:
        async with self._storage.read() as tx:
            await self._require(tx, account_id)
            return await tx.accounts.list_keys(account_id)

    async def revoke_key(self, account_id: UUID, key_id: UUID) -> None:
        async with self._storage.begin() as tx:
            if key_id not in {key.id for key in await tx.accounts.list_keys(account_id)}:
                raise NotFoundError("There is no such API key.")
            await tx.accounts.revoke_keys(account_id, self._clock.now(), key_id)

    # --- Accounts --------------------------------------------------------------------------

    async def create(self, name: str, starting_balance: Decimal, leverage: int) -> Account:
        now = self._clock.now()
        balance = to_amount(starting_balance)
        account = Account(
            id=self._new_id(),
            name=name,
            leverage=leverage,
            starting_balance=balance,
            balance=balance,
            created_at=now,
            updated_at=now,
        )
        async with self._storage.begin() as tx:
            await self._require_free_name(tx, name)
            await tx.accounts.add(account)
            await tx.accounts.add_ledger(
                [LedgerEntry(account.id, LedgerEntryType.DEPOSIT, balance, balance, now)]
            )
        return account

    async def rename(self, account_id: UUID, name: str) -> Account:
        async with self._storage.begin() as tx:
            account = await self._lock(tx, account_id)
            if account.name != name:
                await self._require_free_name(tx, name)
                account.name = name
                await self._save(tx, account)
        return account

    async def change_leverage(self, account_id: UUID, leverage: int) -> Account:
        async with self._storage.begin() as tx:
            account = await self._lock_empty(tx, account_id)
            account.leverage = leverage
            await self._save(tx, account)
        return account

    async def reset(self, account_id: UUID) -> Account:
        async with self._storage.begin() as tx:
            account = await self._lock_empty(tx, account_id)
            now = self._clock.now()
            difference = account.starting_balance - account.balance
            account.balance = account.starting_balance
            account.last_reset_at = now
            await tx.accounts.add_ledger(
                [LedgerEntry(account_id, LedgerEntryType.RESET, difference, account.balance, now)]
            )
            await self._save(tx, account)
        return account

    async def close(self, account_id: UUID) -> tuple[Account, list[UUID]]:
        """Returns the account and the keys that stopped working."""
        async with self._storage.begin() as tx:
            account = await self._lock_empty(tx, account_id)
            account.status = AccountStatus.CLOSED
            revoked = await tx.accounts.revoke_keys(account_id, self._clock.now())
            await self._save(tx, account)
        return account, revoked

    # --- Reading ---------------------------------------------------------------------------

    async def exists(self, account_id: UUID) -> bool:
        async with self._storage.read() as tx:
            return await tx.accounts.get(account_id) is not None

    async def summary(self, account_id: UUID) -> AccountSummary:
        async with self._storage.read() as tx:
            found = await tx.trading.read_trading_accounts([account_id])
            if not found:
                raise NotFoundError("There is no such account.")
            (summary,) = self._summarize(found, await self.mark_price(tx))
        return summary

    async def summaries(self) -> list[AccountSummary]:
        async with self._storage.read() as tx:
            ids = [account.id for account in await tx.accounts.list_all()]
            found = await tx.trading.read_trading_accounts(ids)
            return self._summarize(found, await self.mark_price(tx))

    async def mark_price(self, tx: Transaction) -> Decimal | None:
        return self._live.mark_price or await latest_mark_price(tx, self._instrument_id)

    @staticmethod
    def _summarize(found: Iterable[TradingAccount], mark: Decimal | None) -> list[AccountSummary]:
        summaries = []
        for trading in found:
            unrealized = trading.unrealized_pnl(mark)
            equity = trading.account.balance + unrealized
            summaries.append(
                AccountSummary(
                    account=trading.account,
                    margin_in_use=trading.margin_in_use,
                    reserved_margin=trading.reserved_margin,
                    free_balance=trading.free_balance,
                    unrealized_pnl=unrealized,
                    equity=equity,
                    total_return=to_amount(equity / trading.account.starting_balance - 1),
                )
            )
        return summaries

    # --- Helpers ---------------------------------------------------------------------------

    @staticmethod
    async def _require(tx: Transaction, account_id: UUID) -> Account:
        account = await tx.accounts.get(account_id)
        if account is None:
            raise NotFoundError("There is no such account.")
        return account

    @staticmethod
    async def _lock(tx: Transaction, account_id: UUID) -> Account:
        account = await tx.accounts.lock(account_id)
        if account is None:
            raise NotFoundError("There is no such account.")
        return account

    async def _lock_active(self, tx: Transaction, account_id: UUID) -> Account:
        account = await self._lock(tx, account_id)
        if account.status is AccountStatus.CLOSED:
            raise AccountClosedError("This account is closed.")
        return account

    async def _lock_empty(self, tx: Transaction, account_id: UUID) -> Account:
        account = await self._lock_active(tx, account_id)
        if not await tx.accounts.is_empty(account_id):
            raise AccountNotEmptyError("The account has open positions or unfinished orders.")
        return account

    @staticmethod
    async def _require_free_name(tx: Transaction, name: str) -> None:
        if await tx.accounts.name_exists(name):
            raise NameTakenError("Another account already has this name.")

    async def _save(self, tx: Transaction, account: Account) -> None:
        account.updated_at = max(self._clock.now(), account.updated_at)
        await tx.accounts.save(account)
        await tx.events.publish(AccountUpdated(account.id))
