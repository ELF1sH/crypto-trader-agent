from decimal import Decimal as D

from exchange.domain.statistics import calculate_statistics, largest_drop
from exchange.domain.types import LedgerEntryType


def test_largest_drop_is_measured_from_the_earlier_peak() -> None:
    history = [D(n) for n in (10000, 12000, 9000, 11000, 13000, 12000)]
    assert largest_drop(history) == D("0.25")
    assert largest_drop([]) == D(0)


def test_statistics() -> None:
    stats = calculate_statistics(
        starting_balance=D(10000),
        equity=D(10500),
        totals={
            LedgerEntryType.REALIZED_PNL: D(530),
            LedgerEntryType.FEE: D(-25),
            LedgerEntryType.FUNDING: D(-5),
        },
        finished_results=[D(300), D(-100), D(0), D(300)],
        equity_history=[D(9500), D(10400)],
    )
    assert stats.total_return == D("0.05")
    assert (stats.realized_pnl, stats.fees, stats.funding) == (D(530), D(25), D(-5))
    assert (stats.finished_positions, stats.winning_positions) == (4, 2)
    assert stats.win_rate == D("0.5")
    assert stats.largest_drop == D("0.05")


def test_no_finished_positions_means_no_win_rate() -> None:
    stats = calculate_statistics(
        starting_balance=D(10), equity=D(10), totals={}, finished_results=[], equity_history=[]
    )
    assert stats.win_rate is None
