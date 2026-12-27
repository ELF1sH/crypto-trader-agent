from collections.abc import Iterable, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from exchange.adapters.db import mapping
from exchange.adapters.db.models import (
    AccountRow,
    ApiKeyRow,
    EquitySnapshotRow,
    OrderRow,
    PositionRow,
)
from exchange.domain.entities import Account, LedgerEntry
from exchange.domain.types import UNFINISHED_ORDER_STATUSES, PositionStatus
from exchange.services.ports import ApiKey, EquitySnapshot


class SqlAccountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, account: Account) -> None:
        row = AccountRow(id=account.id)
        mapping.fill_account(row, account)
        self._session.add(row)
        await self._session.flush()

    async def save(self, account: Account) -> None:
        row = await self._session.get_one(AccountRow, account.id)
        mapping.fill_account(row, account)
        await self._session.flush()

    async def get(self, account_id: UUID) -> Account | None:
        row = await self._session.get(AccountRow, account_id)
        return mapping.to_account(row) if row else None

    async def lock(self, account_id: UUID) -> Account | None:
        row = await self._session.get(
            AccountRow, account_id, with_for_update=True, populate_existing=True
        )
        return mapping.to_account(row) if row else None

    async def list_all(self) -> list[Account]:
        rows = await self._session.scalars(select(AccountRow).order_by(AccountRow.created_at))
        return [mapping.to_account(row) for row in rows]

    async def name_exists(self, name: str) -> bool:
        found = await self._session.scalar(select(exists().where(AccountRow.name == name)))
        return bool(found)

    async def is_empty(self, account_id: UUID) -> bool:
        busy = await self._session.scalar(
            select(
                or_(
                    exists().where(
                        PositionRow.account_id == account_id,
                        PositionRow.status == PositionStatus.OPEN,
                    ),
                    exists().where(
                        OrderRow.account_id == account_id,
                        OrderRow.status.in_(UNFINISHED_ORDER_STATUSES),
                    ),
                )
            )
        )
        return not busy

    async def add_ledger(self, entries: Iterable[LedgerEntry]) -> None:
        self._session.add_all([mapping.from_ledger_entry(entry) for entry in entries])
        await self._session.flush()

    async def add_key(self, key: ApiKey) -> None:
        self._session.add(
            ApiKeyRow(
                id=key.id,
                account_id=key.account_id,
                name=key.name,
                key_prefix=key.prefix,
                key_hash=key.key_hash,
                created_at=key.created_at,
            )
        )
        await self._session.flush()

    async def find_key(self, prefix: str) -> ApiKey | None:
        row = await self._session.scalar(select(ApiKeyRow).where(ApiKeyRow.key_prefix == prefix))
        return mapping.to_api_key(row) if row else None

    async def list_keys(self, account_id: UUID) -> list[ApiKey]:
        rows = await self._session.scalars(
            select(ApiKeyRow)
            .where(ApiKeyRow.account_id == account_id)
            .order_by(ApiKeyRow.created_at)
        )
        return [mapping.to_api_key(row) for row in rows]

    async def revoke_keys(
        self, account_id: UUID, now: datetime, key_id: UUID | None = None
    ) -> list[UUID]:
        statement = (
            update(ApiKeyRow)
            .where(ApiKeyRow.account_id == account_id, ApiKeyRow.revoked_at.is_(None))
            .values(revoked_at=now)
            .returning(ApiKeyRow.id)
        )
        if key_id is not None:
            statement = statement.where(ApiKeyRow.id == key_id)
        return list(await self._session.scalars(statement))

    async def mark_key_used(self, key_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(ApiKeyRow).where(ApiKeyRow.id == key_id).values(last_used_at=now)
        )

    async def add_equity_snapshots(self, snapshots: Sequence[EquitySnapshot]) -> None:
        if not snapshots:
            return
        await self._session.execute(
            insert(EquitySnapshotRow)
            .values(
                [
                    {
                        "account_id": snapshot.account_id,
                        "time": snapshot.time,
                        "balance": snapshot.balance,
                        "unrealized_pnl": snapshot.unrealized_pnl,
                        "equity": snapshot.equity,
                    }
                    for snapshot in snapshots
                ]
            )
            .on_conflict_do_nothing()
        )
