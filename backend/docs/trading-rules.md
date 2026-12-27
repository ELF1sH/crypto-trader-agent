# Trading rules

How orders are handled and how every amount is calculated. The code in `domain` follows this file, and its tests use the examples here.

Rates and limits come from the `instruments` table. BTCUSDT values are in the [data model](data-model.md#starting-values-for-btcusdt).

## 1. Terms

| Symbol | Meaning |
|---|---|
| `Q`, `q` | Quantity of the whole position, and of one fill, in BTC |
| `E` | Average entry price |
| `P` | Fill price |
| `Mark` | Mark price: Binance's fair price, harder to manipulate than the last price |
| `L` | Leverage of an opening order |
| `Lp` | Average leverage of the position |
| `M` | Margin set aside for the position |
| `mmr` | Maintenance margin rate, 0.4% |

**Rounding.** All amounts are calculated with exact decimals and saved with 8 decimal places, rounding half to even. Liquidation prices are rounded to the price step: up for a long, down for a short, so the position is never liquidated too late.

**Which side of the book an order uses:**

| | Open | Close |
|---|---|---|
| Long | Buys, uses asks | Sells, uses bids |
| Short | Sells, uses bids | Buys, uses asks |

## 2. Path of an order

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API process
    participant D as PostgreSQL
    participant E as Engine process

    C->>A: 1. New order
    Note over A: 2. Quick checks
    A-->>C: If a check fails: error, nothing is saved
    A->>D: 3. Save order as pending
    A-->>C: 4. Accepted: order id, status pending
    D-)E: 5. NOTIFY: new order
    E->>D: 6. Lock the account, read the order
    Note over E: 7. Trading checks
    E->>D: If a check fails: save as rejected, go to step 10
    Note over E: 8. Decide by order type
    E->>D: 9. Save order, trades, position, ledger, balance
    D-)A: 10. NOTIFY: order updated
    A->>D: 11. Read the new state
    A-)C: 12. WebSocket: order, position, balance

    Note over C,E: Later, on every price update
    Note over E: 13. Was a price reached?
    E->>D: 14. If yes, fill it and save, as in step 9
    D-)A: NOTIFY, as in steps 10-11
    A-)C: WebSocket, as in step 12
```

**Quick checks, by the API.** A failure returns an error and saves nothing.

- The key is valid, and the account is its own and active.
- Price and quantity match the price and quantity steps.
- An opening order is worth at least 50 USDT: quantity × limit price, or × last price for a market order. Closing orders have no minimum.
- Prices are not stale.
- Stop-loss and take-profit orders have action `close`.
- An opening order has a leverage, a whole number from 1 to the instrument's `max_leverage`. A closing order has none.

**Trading checks, by the engine.** A failure saves the order as `rejected`, with a reason.

| Reason | When |
|---|---|
| `insufficient_balance` | The free balance does not cover margin and fees |
| `no_open_position` | A closing order has no open position on that side |
| `trigger_already_reached` | A stop-loss or take-profit would fire immediately |
| `prices_stale` | Prices went stale after the API accepted the order, or the side of the book it needs is empty |
| `engine_offline` | The order was still pending when the engine came back after an outage |

**Safety**

- The balances and positions of a trading account are changed only by the engine. The API only creates accounts and resets empty ones.
- Every change locks the account row first, in both processes. An order can never be both cancelled and filled.
- Sending the same `client_order_id` again returns the first order, not a second one.

## 3. How orders fill

| Type | When it fills | Price | Fee |
|---|---|---|---|
| Market | Immediately | Level by level through the book | Taker |
| Limit, part that can fill immediately | Immediately | Level by level, never worse than the limit price | Taker |
| Limit, waiting part | When the other side of the book reaches the limit price | The limit price | Maker |
| Stop-loss | When the last price reaches the trigger | Like a market order | Taker |
| Take-profit | When the last price reaches the trigger | Like a market order | Taker |
| Liquidation | When the mark price reaches the liquidation price | See [section 8](#8-liquidation) | None |

- **Trades.** Each book level used becomes one trade.
- **Large orders.** The engine sees 20 levels. If they are not enough, the rest of a market order is cancelled. A stop-loss or take-profit continues on the next book update, without waiting for its trigger again.
- **Waiting limit orders** fill up to the quantity shown in the book at the limit price or better. The rest keeps waiting.
- **Triggers.** A long's stop-loss fires at or below its trigger, and its take-profit at or above. For a short it is the other way round. Every price since the previous check counts, so a price that was reached for only a moment still fires.
- **New orders** never react to a price from before the engine accepted them.
- **Closing orders never reverse a position.** If an order is larger than what is left of the position, only what is left is closed and the rest is cancelled.
- **Several at once.** If one price update reaches several things on an account, they are handled in this order: stop-loss, liquidation, take-profit, limit orders.

## 4. Opening and adding to a position

```text
margin for a fill  = P × q / L
fee for a fill     = P × q × fee rate
new entry price    = (E × Q + P × q) / (Q + q)
new Lp             = (E × Q + P × q) / (E × Q / Lp + P × q / L)
```

- **Leverage belongs to each opening order**, and it stays the same while the order waits. There is no setting for the account.
- **Orders with different leverage can open the same position.** Their margins are added together, so the position has one margin and one liquidation price. `Lp` is the average, and shows how large the position is compared with that margin. No other formula uses it. Closing and funding do not change it.

- **Market orders** are all or nothing on balance. The engine works out every fill first. If the free balance does not cover the total margin and fees, the whole order is rejected.
- **Limit orders** need enough free balance for the part that fills now, plus a reservation for the waiting part:

```text
reserved for the waiting part = limit price × waiting quantity × (1 / L + maker fee rate)
```

As the order fills, the reservation turns into margin and fees. The released amount minus the fee becomes the margin exactly, so rounding can never overdraw the account. Cancelling the order releases it.

## 5. Closing a position

```text
long profit   = (P − E) × q
short profit  = (E − P) × q
margin freed  = M × q / Q
```

- The profit or loss and the fee are booked as separate ledger entries. The entry price does not change on a partial close.
- When the quantity reaches zero, the position is `closed` and all its waiting closing orders are cancelled.
- **A loss cannot exceed the margin.** If the loss plus the fee would be more than the margin freed, the position is liquidated instead. This applies to partial closes too. It can only happen when the price jumps past the liquidation price.

## 6. Balance and equity

```text
free balance       = balance − margin of open positions − reserved for waiting limit orders
unrealized profit  = (Mark − E) × Q for a long, (E − Mark) × Q for a short
equity             = balance + unrealized profit of all open positions
```

- Only the free balance can be used for new orders. Unrealized profit cannot.
- The ledger explains the balance. Setting margin aside is not a ledger entry, because the money stays in the account.

## 7. Funding

```text
payment = Mark at the funding time × Q × funding rate
```

- If the rate is positive, longs pay and shorts receive. If it is negative, the other way round.
- It applies to positions that were open at the funding time, with the quantity they had at that moment. Binance publishes the rate a little later. A position that was closed in between still pays or receives, from the free balance.
- Funding times come from Binance. For BTCUSDT they are currently every 8 hours.
- A payment is taken from the free balance first. If that is not enough, the rest comes out of the position's margin, and its liquidation price is recalculated. It never takes more than both together.

## 8. Liquidation

A position is liquidated when its margin plus its unrealized loss falls to the maintenance margin, which is `mmr × Mark × Q`. That gives:

```text
long liquidation price   = (E × Q − M) / (Q × (1 − mmr))
short liquidation price  = (E × Q + M) / (Q × (1 + mmr))
```

- It is recalculated whenever the quantity, entry price or margin changes. A result of zero or less is saved as zero: the position cannot be liquidated.
- The whole position closes at once, and all its margin is lost. The rest of the account is not touched.
- The engine creates an order of type `liquidation`, already filled, with one trade. The trade's price is the one at which the loss equals the margin: `E − M / Q` for a long, `E + M / Q` for a short. There is no separate fee.

## 9. Recovery after an outage

The steps are in [architecture, section 4](architecture.md#4-outage-recovery). Each missed minute is checked against its candles, in this order:

| Step | Reached when | Fill price |
|---|---|---|
| 1. Funding | It was due in this minute | Not a fill, see [section 7](#7-funding) |
| 2. Stop-loss | The last price candle touches the trigger | The trigger price, or the minute's opening price if that is worse |
| 3. Liquidation | The mark price candle touches the liquidation price | See [section 8](#8-liquidation) |
| 4. Take-profit | The last price candle touches the trigger | The trigger price |
| 5. Limit order | The last price candle touches the limit price | The limit price |

- Normal fees apply: taker for stop-loss and take-profit, maker for limit orders.
- Orders fill completely, because the past order book is not known. No extra price loss is added.
- A stop-loss or take-profit that was already partly filled closes the rest at the first missed minute's opening price.
- An order placed, or a position opened or changed, during a minute is checked from the next minute on.
- Recovered trades get the last moment of their minute as their time.
- If funding has no mark price, the opening price of that minute's mark price candle is used.
- Every trade from recovery is marked `is_recovered`.
- **The minute in which live prices came back** is checked the same way once it has finished, but only for orders and positions that existed before it started. This catches a price that was reached just before the reconnection.

## 10. States

### Order

```mermaid
stateDiagram-v2
    [*] --> pending: API saves the order
    pending --> rejected: Check fails
    pending --> open: Engine accepts it
    pending --> cancelled: User cancels in time
    open --> partially_filled: Some of it is filled
    open --> filled: Filled in one go
    open --> cancelled: User cancels, or its position is closed
    partially_filled --> filled: The rest is filled
    partially_filled --> cancelled: The rest is cancelled
    rejected --> [*]
    filled --> [*]
    cancelled --> [*]
```

- `rejected`, `filled` and `cancelled` are final. The filled part of a cancelled order stays valid.
- A market order passes through `open` immediately, in the same transaction.
- A liquidation order is created by the engine, so it skips `pending` and the checks.

### Position

```mermaid
stateDiagram-v2
    [*] --> open: First fill
    open --> open: More in the same direction, or part is closed
    open --> closed: The rest is closed by the user, a stop-loss or a take-profit
    open --> liquidated: Mark price reaches the liquidation price
    closed --> [*]
    liquidated --> [*]
```

- `closed` and `liquidated` are final. The next order in the same direction starts a new position.
- A long and a short are two separate positions, each with its own margin.

## 11. Account rules

- **Cancelling.** The API locks the account, cancels the order if it is not finished, releases its reservation and notifies the engine. This also works while prices are stale.
- **Resetting and closing an account** are allowed only when it has no open positions and no unfinished orders.
- **Resetting** sets the balance to the starting balance with one `reset` ledger entry. History stays, and statistics start again.
- **Closing** an account revokes its API keys. Its history stays readable for the admin.

## 12. Statistics

Counted since the account was created or last reset.

| Statistic | Calculation |
|---|---|
| Return | Equity / starting balance − 1 |
| Net result of a position | Realized profit − fees ± funding |
| Win rate | Finished positions with a net result above zero / all finished positions. A liquidated position counts as finished |
| Largest drop | The biggest fall of equity from an earlier peak, in percent, from the 5-minute equity snapshots |
| Totals | Realized profit, fees and funding, summed from the ledger |

## 13. Worked example

An account with 10,000 USDT. Every opening order has 20x leverage.

| Step | Calculation | Balance | Margin | Free |
|---|---|---|---|---|
| Start | | 10,000.00 | 0 | 10,000.00 |
| Buy 0.1 BTC long at 100,000, market | Margin 10,000 / 20 = 500. Fee 10,000 × 0.05% = 5 | 9,995.00 | 500 | 9,495.00 |
| Add 0.1 BTC at 98,000, market | Margin 490, fee 4.90. Entry price is now 99,000 | 9,990.10 | 990 | 9,000.10 |
| Funding of 0.01% at mark price 99,500 | 99,500 × 0.2 × 0.01% = 1.99 | 9,988.11 | 990 | 8,998.11 |
| Close all at 101,000, market | Profit 2,000 × 0.2 = 400. Fee 20,200 × 0.05% = 10.10 | 10,378.01 | 0 | 10,378.01 |

- **Liquidation price** after the first step: (10,000 − 500) / (0.1 × 0.996) = 95,381.53, saved as 95,381.60. A short with the same numbers: (10,000 + 500) / (0.1 × 1.004) = 104,581.67, saved as 104,581.60.
- **After adding:** (19,800 − 990) / (0.2 × 0.996) = 94,427.71, saved as 94,427.80.
- **If it were liquidated** after the funding step instead of closed, the account would lose the 990 margin and keep 8,998.11.
- **Equity** at mark price 99,500, after funding: 9,988.11 + 500 × 0.2 = 10,088.11.
- **With different leverage:** if the first order had 5x, its margin would be 2,000. After adding at 20x, the margin is 2,490, the average leverage 19,800 / 2,490 = 7.95, and the liquidation price (19,800 − 2,490) / (0.2 × 0.996) = 86,897.59, saved as 86,897.60.

## 14. Simplifications compared with Binance

| Here | On Binance |
|---|---|
| One maintenance rate for every position size | Higher rates for larger positions. Positions above 300,000 USDT would be liquidated earlier there |
| Liquidation closes everything at once and loses the whole margin | Large positions are reduced in steps, and some margin may be left |
| Our orders do not affect the real book, so two orders can use the same quantity | Each quantity can be used once |
| A waiting limit order fills as soon as the price is reached | It waits in a queue behind earlier orders at the same price |
| 20 book levels | The whole book |
| Prices and the order book arrive on separate streams, and the book can be up to about 0.2 seconds behind. In a fast move, a stop-loss may fill at the price from just before the move | The order meets the book of that exact moment, so such a fill is usually a little worse |
| Regular-user fees | Discounts for volume and for paying in BNB |
