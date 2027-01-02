"""Random sequences of orders, prices, funding and missed minutes keep every rule."""

from datetime import timedelta
from decimal import Decimal as D
from uuid import UUID

from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from exchange.domain.market import MarketSnapshot
from exchange.domain.types import OrderAction, PositionStatus
from tests.unit.builders import BTC, NOW, levels, make_account, make_order, market, minute

prices = st.integers(min_value=300_000, max_value=3_000_000).map(lambda n: str(D(n) / 10))
quantities = st.integers(min_value=1, max_value=3_000).map(lambda n: str(D(n) / 1000))
sides = st.sampled_from(["long", "short"])
leverages = st.integers(1, 20)


@st.composite
def markets(draw: st.DrawFn) -> MarketSnapshot:
    price = D(draw(prices))
    steps = draw(st.lists(st.tuples(st.integers(1, 5000), quantities), min_size=1, max_size=4))
    asks, bids, offset = [], [], D(0)
    for step, quantity in steps:
        offset += D(step) / 10
        asks.append((str(price + offset), quantity))
        bids.append((str(max(price - offset, D("0.1"))), quantity))
    return market(str(price), mark=draw(prices), bids=levels(*bids), asks=levels(*asks))


class RandomTrading(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.trading = make_account(balance="10000")
        self.clock = NOW
        self.minutes = 0

    @rule(
        kind=st.sampled_from(["market", "limit"]),
        side=sides,
        quantity=quantities,
        limit=prices,
        snapshot=markets(),
        action=st.sampled_from(["open", "close"]),
        leverage=leverages,
    )
    def place(
        self,
        kind: str,
        side: str,
        quantity: str,
        limit: str,
        snapshot: MarketSnapshot,
        action: str,
        leverage: int,
    ) -> None:
        order = make_order(
            self.trading,
            kind,
            quantity,
            side=side,
            action=action,
            limit=limit if kind == "limit" else None,
            leverage=leverage,
            at=self.clock,
        )
        self.trading.submit(order, BTC, snapshot, self.clock)

    @rule(
        kind=st.sampled_from(["stop_loss", "take_profit"]),
        side=sides,
        quantity=quantities,
        trigger=prices,
        snapshot=markets(),
    )
    def protect(
        self, kind: str, side: str, quantity: str, trigger: str, snapshot: MarketSnapshot
    ) -> None:
        order = make_order(
            self.trading, kind, quantity, side=side, action="close", trigger=trigger, at=self.clock
        )
        self.trading.submit(order, BTC, snapshot, self.clock)

    @rule(snapshot=markets())
    def move(self, snapshot: MarketSnapshot) -> None:
        self.trading.on_market(BTC, snapshot, self.clock)

    @rule(
        values=st.lists(prices, min_size=3, max_size=3),
        marks=st.lists(prices, min_size=3, max_size=3),
    )
    def miss_a_minute(self, values: list[str], marks: list[str]) -> None:
        def bar(found: list[str]) -> tuple[str, str, str]:
            low, middle, high = sorted(found, key=D)
            return middle, high, low

        self.minutes += 1
        self.clock = NOW + timedelta(minutes=self.minutes)
        self.trading.replay_minute(BTC, minute(self.minutes, bar(values), bar(marks)))

    @rule(rate=st.integers(-300, 300), mark=prices)
    def fund(self, rate: int, mark: str) -> None:
        for position in self.trading.positions:
            self.trading.charge_funding(
                position, position.quantity, D(rate) / 10000, D(mark), self.clock, BTC, self.clock
            )

    @invariant()
    def free_balance_is_never_negative(self) -> None:
        assert self.trading.free_balance >= 0

    @invariant()
    def ledger_adds_up_to_the_balance(self) -> None:
        total = sum((entry.amount for entry in self.trading.changes.ledger), D(10000))
        assert total == self.trading.account.balance
        if self.trading.changes.ledger:
            assert self.trading.changes.ledger[-1].balance_after == total

    @invariant()
    def finished_positions_are_empty_and_have_no_waiting_orders(self) -> None:
        sides = {position.side for position in self.trading.positions}
        for order in self.trading.orders:
            if order.is_active and order.action is OrderAction.CLOSE:
                assert order.position_side in sides
        for position in self.trading.changes.positions.values():
            assert (position.quantity == 0) == (position.status is not PositionStatus.OPEN)

    @invariant()
    def leverage_lies_between_that_of_the_orders(self) -> None:
        # An order can outlive its position and open another one, so only trades know all of them.
        changes = self.trading.changes
        used: dict[UUID, list[int]] = {}
        for trade in changes.trades:
            leverage = changes.orders[trade.order_id].leverage
            if leverage is not None:
                used.setdefault(trade.position_id, []).append(leverage)
        for position in changes.positions.values():
            assert min(used[position.id]) <= position.leverage <= max(used[position.id])

    @invariant()
    def reservations_belong_to_waiting_orders(self) -> None:
        assert all(o.is_active or o.reserved_margin == 0 for o in self.trading.orders)


RandomTrading.TestCase.settings = settings(max_examples=150, stateful_step_count=30, deadline=None)
TestRandomTrading = RandomTrading.TestCase


@given(entry=prices, exit_price=prices, quantity=quantities, side=sides, leverage=leverages)
@settings(max_examples=300, deadline=None)
def test_a_position_never_loses_more_than_its_margin(
    entry: str, exit_price: str, quantity: str, side: str, leverage: int
) -> None:
    trading = make_account(balance="1000000")
    opening = make_order(trading, "market", quantity, side=side, leverage=leverage)
    trading.submit(opening, BTC, market(entry), NOW)
    (position,) = trading.positions
    margin, balance = position.margin, trading.account.balance
    closing = make_order(trading, "market", quantity, side=side, action="close")
    trading.submit(closing, BTC, market(exit_price), NOW)
    assert trading.positions == []
    assert trading.account.balance >= balance - margin
