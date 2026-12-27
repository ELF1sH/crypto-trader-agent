"""Account statistics, defined in docs/trading-rules.md, section 12."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from exchange.domain.formulas import ZERO, to_amount
from exchange.domain.types import LedgerEntryType


@dataclass(frozen=True, slots=True)
class Statistics:
    equity: Decimal
    total_return: Decimal
    realized_pnl: Decimal
    fees: Decimal
    funding: Decimal
    finished_positions: int
    winning_positions: int
    win_rate: Decimal | None
    largest_drop: Decimal


def largest_drop(equities: Iterable[Decimal]) -> Decimal:
    """Biggest fall from an earlier peak, as a share of that peak."""
    peak = ZERO
    worst = ZERO
    for equity in equities:
        peak = max(peak, equity)
        if peak > ZERO:
            worst = max(worst, (peak - equity) / peak)
    return to_amount(worst)


def calculate_statistics(
    *,
    starting_balance: Decimal,
    equity: Decimal,
    totals: Mapping[LedgerEntryType, Decimal],
    finished_results: Iterable[Decimal],
    equity_history: Iterable[Decimal],
) -> Statistics:
    """`finished_results` holds the net result of each finished position."""
    results = list(finished_results)
    winning = sum(1 for result in results if result > ZERO)
    return Statistics(
        equity=equity,
        total_return=to_amount(equity / starting_balance - 1),
        realized_pnl=totals.get(LedgerEntryType.REALIZED_PNL, ZERO),
        fees=-totals.get(LedgerEntryType.FEE, ZERO),
        funding=totals.get(LedgerEntryType.FUNDING, ZERO),
        finished_positions=len(results),
        winning_positions=winning,
        win_rate=to_amount(Decimal(winning) / len(results)) if results else None,
        largest_drop=largest_drop([starting_balance, *equity_history, equity]),
    )
