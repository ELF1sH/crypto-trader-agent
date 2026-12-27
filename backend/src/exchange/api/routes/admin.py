"""Managing accounts and API keys. Needs the admin key."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from exchange.api.dependencies import AccountId, Parts, get_admin
from exchange.api.errors import describe
from exchange.api.schemas import (
    AccountChange,
    AccountIn,
    AccountOut,
    ApiKeyIn,
    ApiKeyOut,
    NewApiKeyOut,
)
from exchange.api.websocket import Hub

router = APIRouter(
    prefix="/accounts",
    tags=["Admin"],
    dependencies=[Depends(get_admin)],
    responses=describe("invalid_api_key", "admin_required", "invalid_request"),
)


@router.get("", summary="All accounts")
async def list_accounts(parts: Parts) -> list[AccountOut]:
    return [AccountOut.build(summary) for summary in await parts.accounts.summaries()]


@router.post(
    "",
    summary="Create an account",
    status_code=status.HTTP_201_CREATED,
    responses=describe("name_taken"),
)
async def create_account(new: AccountIn, parts: Parts) -> AccountOut:
    created = await parts.accounts.create(new.name, new.starting_balance, new.leverage)
    return AccountOut.build(await parts.accounts.summary(created.id))


@router.patch(
    "/{account_id}", summary="Rename an account", responses=describe("not_found", "name_taken")
)
async def rename_account(account_id: AccountId, change: AccountChange, parts: Parts) -> AccountOut:
    await parts.accounts.rename(account_id, change.name)
    return AccountOut.build(await parts.accounts.summary(account_id))


@router.post(
    "/{account_id}/reset",
    summary="Back to the starting balance",
    description="Only without open positions and unfinished orders. The history stays.",
    responses=describe("not_found", "account_not_empty", "account_closed"),
)
async def reset_account(account_id: AccountId, parts: Parts) -> AccountOut:
    await parts.accounts.reset(account_id)
    return AccountOut.build(await parts.accounts.summary(account_id))


@router.post(
    "/{account_id}/close",
    summary="Close an account and revoke its keys",
    description="Only without open positions and unfinished orders. It cannot be opened again.",
    responses=describe("not_found", "account_not_empty", "account_closed"),
)
async def close_account(account_id: AccountId, parts: Parts, request: Request) -> AccountOut:
    _, revoked = await parts.accounts.close(account_id)
    hub: Hub = request.app.state.hub
    hub.disconnect_keys(revoked)
    return AccountOut.build(await parts.accounts.summary(account_id))


@router.get(
    "/{account_id}/api-keys",
    summary="API keys, without the secret part",
    responses=describe("not_found"),
)
async def list_api_keys(account_id: AccountId, parts: Parts) -> list[ApiKeyOut]:
    return [ApiKeyOut.model_validate(key) for key in await parts.accounts.list_keys(account_id)]


@router.post(
    "/{account_id}/api-keys",
    summary="Create an API key",
    description="The full key is in this answer only. It cannot be shown again.",
    status_code=status.HTTP_201_CREATED,
    responses=describe("not_found", "account_closed"),
)
async def create_api_key(account_id: AccountId, new: ApiKeyIn, parts: Parts) -> NewApiKeyOut:
    key, full = await parts.accounts.create_key(account_id, new.name)
    return NewApiKeyOut(**ApiKeyOut.model_validate(key).model_dump(), key=full)


@router.delete(
    "/{account_id}/api-keys/{key_id}",
    summary="Revoke an API key",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=describe("not_found"),
)
async def revoke_api_key(
    account_id: AccountId, key_id: UUID, parts: Parts, request: Request
) -> None:
    await parts.accounts.revoke_key(account_id, key_id)
    hub: Hub = request.app.state.hub
    hub.disconnect_keys([key_id])
