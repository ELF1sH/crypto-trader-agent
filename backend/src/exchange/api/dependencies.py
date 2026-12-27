"""Who is asking, and which account may they reach."""

import base64
import binascii
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Query, Request, Security
from fastapi.security import APIKeyHeader

from exchange.bootstrap import ApiParts
from exchange.services.accounts import Principal
from exchange.services.errors import AdminRequiredError, InvalidRequestError, NotFoundError
from exchange.services.ports import PageKey

KEY_HEADER = "X-API-Key"
api_key = APIKeyHeader(
    name=KEY_HEADER, auto_error=False, description="An account's API key, or the admin key"
)


def get_parts(request: Request) -> ApiParts:
    parts: ApiParts = request.app.state.parts
    return parts


Parts = Annotated[ApiParts, Depends(get_parts)]


async def get_principal(parts: Parts, key: Annotated[str | None, Security(api_key)]) -> Principal:
    return await parts.accounts.authenticate(key)


AnyKey = Annotated[Principal, Depends(get_principal)]


async def get_admin(principal: AnyKey) -> Principal:
    if not principal.is_admin:
        raise AdminRequiredError("This needs the admin key.")
    return principal


async def get_account_id(account_id: UUID, principal: AnyKey, parts: Parts) -> UUID:
    """The only way routes get an account ID. Another account looks like one that is not there."""
    if not principal.can_access(account_id) or not await parts.accounts.exists(account_id):
        raise NotFoundError("There is no such account.")
    return account_id


AccountId = Annotated[UUID, Depends(get_account_id)]
Limit = Annotated[int, Query(ge=1, le=1000)]
Cursor = Annotated[str | None, Query(max_length=200, description="`next_cursor` of the last page")]


# --- Pages ------------------------------------------------------------------------------------


def write_cursor(*parts: object) -> str:
    text = "|".join(part.isoformat() if isinstance(part, datetime) else str(part) for part in parts)
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _read[T](cursor: str | None, parse: Callable[[str], T]) -> T | None:
    if cursor is None:
        return None
    try:
        return parse(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode())
    except (ValueError, binascii.Error) as error:
        raise InvalidRequestError("This cursor is not valid.", field="cursor") from error


def read_time_cursor(cursor: str | None) -> datetime | None:
    return _read(cursor, datetime.fromisoformat)


def read_number_cursor(cursor: str | None) -> int | None:
    return _read(cursor, int)


def read_page_key(cursor: str | None) -> PageKey | None:
    def parse(text: str) -> PageKey:
        time, _, row_id = text.partition("|")
        return datetime.fromisoformat(time), UUID(row_id)

    return _read(cursor, parse)


def cut_page[T](
    found: Sequence[T], limit: int, key: Callable[[T], tuple[object, ...]]
) -> tuple[list[T], str | None]:
    """Callers read one row more than the page holds, to know whether another page follows."""
    page = list(found[:limit])
    return page, write_cursor(*key(page[-1])) if len(found) > limit else None
