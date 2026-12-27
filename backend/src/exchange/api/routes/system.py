from fastapi import APIRouter, Depends

from exchange.api.dependencies import Parts, get_admin, get_principal
from exchange.api.errors import describe
from exchange.api.schemas import DataAgeOut, DataHealthOut, HealthOut, StatusOut

router = APIRouter(tags=["System"])


def build_status(parts: Parts) -> StatusOut:
    age = parts.live.price_age
    return StatusOut(
        status=parts.live.status,
        price_age_seconds=round(age.total_seconds(), 1) if age is not None else None,
    )


@router.get(
    "/system/status",
    summary="Whether trading is live",
    dependencies=[Depends(get_principal)],
    responses=describe("invalid_api_key"),
)
async def system_status(parts: Parts) -> StatusOut:
    return build_status(parts)


@router.get(
    "/system/data-health",
    summary="Age and gaps of each kind of data",
    dependencies=[Depends(get_admin)],
    responses=describe("invalid_api_key", "admin_required"),
)
async def data_health(parts: Parts) -> DataHealthOut:
    found = await parts.market_queries.data_health(parts.instrument.symbol)
    return DataHealthOut(
        status=parts.live.status,
        data=[
            DataAgeOut(
                name=row.name,
                newest=row.newest,
                age_seconds=round(row.age.total_seconds(), 1) if row.age is not None else None,
                missing_last_day=row.missing_last_day,
            )
            for row in found.data
        ],
        database_bytes=found.database_bytes,
        free_disk_bytes=parts.free_disk_bytes(),
    )


@router.get("/health", summary="For Docker: the API runs and reaches Postgres")
async def health(parts: Parts) -> HealthOut:
    async with parts.storage.read() as tx:
        await tx.market.instruments()
    return HealthOut()
