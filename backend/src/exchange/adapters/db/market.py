from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Numeric,
    Select,
    and_,
    bindparam,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from exchange.adapters.db import mapping
from exchange.adapters.db.models import (
    Base,
    CandleRow,
    EngineCheckpointRow,
    FearGreedRow,
    FundingRateRow,
    InstrumentRow,
    MarkCandleRow,
    MarketMetricsRow,
    OrderBookSnapshotRow,
)
from exchange.domain.candles import MINUTE, Candle, Interval, floor_time
from exchange.domain.market import BookLevel, Instrument, OrderBook
from exchange.services.ports import (
    BookSnapshot,
    FearGreed,
    FundingRate,
    MarketMetrics,
    SeriesName,
    TimeRange,
)

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SERIES: dict[SeriesName, tuple[type[Base], InstrumentedAttribute[datetime], timedelta]] = {
    SeriesName.CANDLES: (CandleRow, CandleRow.open_time, MINUTE),
    SeriesName.MARK_CANDLES: (MarkCandleRow, MarkCandleRow.open_time, MINUTE),
    SeriesName.METRICS: (MarketMetricsRow, MarketMetricsRow.time, 5 * MINUTE),
}
METRIC_COLUMNS = (
    "open_interest",
    "open_interest_value",
    "top_account_ratio",
    "top_position_ratio",
    "all_account_ratio",
    "taker_volume_ratio",
)
PRICES = ("open", "high", "low", "close")
VOLUMES = (
    "volume",
    "quote_volume",
    "trade_count",
    "taker_buy_volume",
    "taker_buy_quote_volume",
)


def _dump(levels: Sequence[BookLevel]) -> list[list[str]]:
    return [[str(level.price), str(level.quantity)] for level in levels]


def _parse(levels: list[list[str]]) -> tuple[BookLevel, ...]:
    return tuple(BookLevel(Decimal(price), Decimal(quantity)) for price, quantity in levels)


class SqlMarketRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def instrument(self, symbol: str) -> Instrument | None:
        row = await self._session.scalar(
            select(InstrumentRow).where(InstrumentRow.symbol == symbol)
        )
        return mapping.to_instrument(row) if row else None

    async def instruments(self) -> list[Instrument]:
        rows = await self._session.scalars(select(InstrumentRow).order_by(InstrumentRow.id))
        return [mapping.to_instrument(row) for row in rows]

    # --- Inserts ---------------------------------------------------------------------------

    async def _insert(
        self,
        model: type[Base],
        rows: Sequence[object],
        columns: Sequence[str],
        instrument_id: int | None,
        complete: Collection[str] = (),
    ) -> int:
        """Insert many rows with one array per column, which is fast for whole months.

        Existing rows are kept. Only columns named in `complete` are filled in if still empty.
        """
        if not rows:
            return 0
        table = model.__table__
        arrays = [
            func.unnest(
                bindparam(
                    f"{name}_values",
                    [getattr(row, name) for row in rows],
                    ARRAY(table.c[name].type),
                )
            ).label(name)
            for name in columns
        ]
        names = list(columns)
        source: Select[Any] = select(*arrays)
        if instrument_id is not None:
            values = source.subquery()
            source = select(literal(instrument_id, table.c.instrument_id.type), *values.c)
            names = ["instrument_id", *names]
        statement = insert(model).from_select(names, source)
        if complete:
            statement = statement.on_conflict_do_update(
                index_elements=[column for column in table.c if column.primary_key],
                set_={
                    name: func.coalesce(table.c[name], statement.excluded[name])
                    for name in complete
                },
                where=or_(
                    *(
                        and_(table.c[name].is_(None), statement.excluded[name].is_not(None))
                        for name in complete
                    )
                ),
            )
        else:
            statement = statement.on_conflict_do_nothing()
        result = await self._session.execute(statement)
        return int(getattr(result, "rowcount", 0))

    async def add_candles(self, instrument_id: int, candles: Sequence[Candle]) -> int:
        columns = ("open_time", *PRICES, *VOLUMES)
        return await self._insert(CandleRow, candles, columns, instrument_id)

    async def add_mark_candles(self, instrument_id: int, candles: Sequence[Candle]) -> int:
        return await self._insert(MarkCandleRow, candles, ("open_time", *PRICES), instrument_id)

    async def add_funding_rates(self, instrument_id: int, rates: Sequence[FundingRate]) -> int:
        columns = ("funding_time", "rate", "mark_price")
        return await self._insert(FundingRateRow, rates, columns, instrument_id, ["mark_price"])

    async def add_metrics(self, instrument_id: int, metrics: Sequence[MarketMetrics]) -> int:
        columns = ("time", *METRIC_COLUMNS)
        return await self._insert(MarketMetricsRow, metrics, columns, instrument_id, METRIC_COLUMNS)

    async def add_book_snapshot(self, instrument_id: int, snapshot: BookSnapshot) -> int:
        result = await self._session.execute(
            insert(OrderBookSnapshotRow)
            .values(
                instrument_id=instrument_id,
                time=snapshot.time,
                bids=_dump(snapshot.book.bids),
                asks=_dump(snapshot.book.asks),
            )
            .on_conflict_do_nothing()
        )
        return int(getattr(result, "rowcount", 0))

    async def add_fear_greed(self, values: Sequence[FearGreed]) -> int:
        return await self._insert(FearGreedRow, values, ("date", "value", "classification"), None)

    # --- Gaps ------------------------------------------------------------------------------

    async def bounds(self, series: SeriesName, instrument_id: int) -> TimeRange | None:
        model, time, _ = SERIES[series]
        same = model.__table__.c.instrument_id == instrument_id
        first = await self._session.scalar(select(func.min(time)).where(same))
        last = await self._session.scalar(select(func.max(time)).where(same))
        return None if first is None or last is None else (first, last)

    async def count(
        self, series: SeriesName, instrument_id: int, start: datetime, end: datetime
    ) -> int:
        model, time, _ = SERIES[series]
        found = await self._session.scalar(
            select(func.count())
            .select_from(model)
            .where(model.__table__.c.instrument_id == instrument_id, time >= start, time < end)
        )
        return found or 0

    async def missing(
        self, series: SeriesName, instrument_id: int, start: datetime, end: datetime
    ) -> list[TimeRange]:
        if start > end:
            return []
        model, time, step = SERIES[series]
        table = model.__table__
        conditions: list[ColumnElement[bool]] = [
            table.c.instrument_id == instrument_id,
            time.between(start, end),
        ]
        if series is SeriesName.METRICS:
            # A row with an empty metric is still worth asking for again.
            conditions += [table.c[name].is_not(None) for name in METRIC_COLUMNS]
        found = (
            select(time.label("time"), func.lead(time).over(order_by=time).label("next"))
            .where(*conditions)
            .subquery()
        )
        first, last = (
            await self._session.execute(select(func.min(found.c.time), func.max(found.c.time)))
        ).one()
        if first is None or last is None:
            return [(start, end)]
        gaps = await self._session.execute(
            select(found.c.time, found.c.next)
            .where(found.c.next > found.c.time + step)
            .order_by(found.c.time)
        )
        ranges = [(before + step, after - step) for before, after in gaps]
        if first > start:
            ranges.insert(0, (start, first - step))
        if last < end:
            ranges.append((last + step, end))
        return ranges

    # --- Reading ---------------------------------------------------------------------------

    async def candles(
        self,
        instrument_id: int,
        interval: Interval,
        *,
        mark: bool,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[Candle]:
        series = SeriesName.MARK_CANDLES if mark else SeriesName.CANDLES
        bounds = await self.bounds(series, instrument_id)
        if bounds is None:
            return []
        step = interval.duration
        # The newest interval counts only once its last minute has been saved.
        last_open = floor_time(bounds[1] + MINUTE, step) - step
        if end is not None:
            last_open = min(last_open, floor_time(end, step))
        if start is None:
            first_open = last_open - step * (limit - 1)
        else:
            earliest = max(start, bounds[0])
            first_open = floor_time(earliest, step)
            if first_open < start:
                first_open += step
            last_open = min(last_open, first_open + step * (limit - 1))

        columns = PRICES if mark else (*PRICES, *VOLUMES)
        model = MarkCandleRow if mark else CandleRow
        table = model.__table__
        time = table.c.open_time
        statement = select(time, *(table.c[name] for name in columns)).where(
            table.c.instrument_id == instrument_id, time >= first_open, time < last_open + step
        )
        if interval is Interval.M1:
            rows = await self._session.execute(statement.order_by(time))
        else:
            minutes = statement.subquery()
            bucket = func.date_bin(step, minutes.c.open_time, EPOCH).label("bucket")

            def edge(name: str, *, latest: bool) -> ColumnElement[Decimal]:
                order = minutes.c.open_time.desc() if latest else minutes.c.open_time.asc()
                values = func.array_agg(
                    aggregate_order_by(minutes.c[name], order), type_=ARRAY(Numeric(20, 8))
                )
                return values[1]

            aggregates: list[ColumnElement[Any]] = [
                edge("open", latest=False),
                func.max(minutes.c.high),
                func.min(minutes.c.low),
                edge("close", latest=True),
            ]
            if not mark:
                aggregates += [func.sum(minutes.c[name]) for name in VOLUMES]
            rows = await self._session.execute(
                select(bucket, *aggregates).group_by(bucket).order_by(bucket)
            )
        return [Candle(*row) for row in rows]

    @staticmethod
    def _between[S: Select[*tuple[Any, ...]], V: (datetime, date)](
        statement: S,
        time: InstrumentedAttribute[V],
        start: V | None,
        end: V | None,
        limit: int,
    ) -> S:
        if start is not None:
            statement = statement.where(time >= start)
        if end is not None:
            statement = statement.where(time <= end)
        return statement.order_by(time.desc() if start is None else time).limit(limit)

    async def funding_rates(
        self, instrument_id: int, *, start: datetime | None, end: datetime | None, limit: int
    ) -> list[FundingRate]:
        statement = select(FundingRateRow).where(FundingRateRow.instrument_id == instrument_id)
        rows = await self._session.scalars(
            self._between(statement, FundingRateRow.funding_time, start, end, limit)
        )
        found = [FundingRate(row.funding_time, row.rate, row.mark_price) for row in rows]
        return sorted(found, key=lambda rate: rate.funding_time)

    async def metrics(
        self, instrument_id: int, *, start: datetime | None, end: datetime | None, limit: int
    ) -> list[MarketMetrics]:
        statement = select(MarketMetricsRow).where(MarketMetricsRow.instrument_id == instrument_id)
        rows = await self._session.scalars(
            self._between(statement, MarketMetricsRow.time, start, end, limit)
        )
        found = [
            MarketMetrics(row.time, *(getattr(row, name) for name in METRIC_COLUMNS))
            for row in rows
        ]
        return sorted(found, key=lambda metrics: metrics.time)

    async def book_snapshots(
        self, instrument_id: int, *, start: datetime | None, end: datetime | None, limit: int
    ) -> list[BookSnapshot]:
        statement = select(OrderBookSnapshotRow).where(
            OrderBookSnapshotRow.instrument_id == instrument_id
        )
        rows = await self._session.scalars(
            self._between(statement, OrderBookSnapshotRow.time, start, end, limit)
        )
        found = [
            BookSnapshot(row.time, OrderBook(_parse(row.bids), _parse(row.asks))) for row in rows
        ]
        return sorted(found, key=lambda snapshot: snapshot.time)

    async def fear_greed(
        self, *, start: date | None, end: date | None, limit: int
    ) -> list[FearGreed]:
        rows = await self._session.scalars(
            self._between(select(FearGreedRow), FearGreedRow.date, start, end, limit)
        )
        found = [FearGreed(row.date, row.value, row.classification) for row in rows]
        return sorted(found, key=lambda value: value.date)

    # --- Progress and health ---------------------------------------------------------------

    async def checkpoint(self, instrument_id: int, task: str) -> datetime | None:
        return await self._session.scalar(
            select(EngineCheckpointRow.last_processed_at).where(
                EngineCheckpointRow.instrument_id == instrument_id, EngineCheckpointRow.task == task
            )
        )

    async def save_checkpoint(self, instrument_id: int, task: str, time: datetime) -> None:
        statement = insert(EngineCheckpointRow).values(
            instrument_id=instrument_id, task=task, last_processed_at=time
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[EngineCheckpointRow.instrument_id, EngineCheckpointRow.task],
                set_={
                    "last_processed_at": statement.excluded.last_processed_at,
                    "updated_at": func.now(),
                },
                where=EngineCheckpointRow.last_processed_at < statement.excluded.last_processed_at,
            )
        )

    async def latest_times(self, instrument_id: int) -> dict[str, datetime | None]:
        latest: dict[str, datetime | None] = {}
        columns: list[InstrumentedAttribute[datetime]] = [
            CandleRow.open_time,
            MarkCandleRow.open_time,
            FundingRateRow.funding_time,
            MarketMetricsRow.time,
            OrderBookSnapshotRow.time,
        ]
        for column in columns:
            table = column.class_.__table__
            latest[table.name] = await self._session.scalar(
                select(func.max(column)).where(table.c.instrument_id == instrument_id)
            )
        day = await self._session.scalar(select(func.max(FearGreedRow.date)))
        latest["fear_greed"] = (
            datetime(day.year, day.month, day.day, tzinfo=UTC) if day is not None else None
        )
        return latest

    async def database_size(self) -> int:
        size = await self._session.scalar(select(func.pg_database_size(func.current_database())))
        return size or 0
