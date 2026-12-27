# Data model

The Postgres schema: 15 tables. For how the values are calculated, see [trading rules](trading-rules.md).

## 1. Conventions

- **Exact numbers.** Money, prices and quantities are `numeric(20, 8)`. Rates and ratios are `numeric(12, 8)`. Floats are never used.
- **Time.** Every time is `timestamptz`, in UTC. Candles are identified by the time they open.
- **IDs.** Trading tables use UUIDs. `ledger_entries` uses an increasing number, so entries keep their order.
- **History stays.** Trades and ledger entries are never edited or deleted. Accounts, orders and positions are never deleted.

## 2. Accounts and trading

```mermaid
erDiagram
    accounts ||--o{ api_keys : has
    accounts ||--o{ equity_snapshots : has
    accounts ||--o{ ledger_entries : has
    accounts ||--o{ orders : places
    accounts ||--o{ positions : holds
    instruments ||--o{ orders : "is traded in"
    instruments ||--o{ positions : "is held in"
    positions |o--o{ orders : "is changed by"
    orders ||--o{ trades : "is filled by"
    positions ||--o{ trades : "is changed by"
    positions |o--o{ ledger_entries : explains
    trades |o--o{ ledger_entries : explains

    accounts {
        uuid id PK
        text name UK
        enum status
        numeric starting_balance
        numeric balance
        timestamptz last_reset_at "null"
        timestamptz created_at
        timestamptz updated_at
    }
    api_keys {
        uuid id PK
        uuid account_id FK
        text name
        text key_prefix UK
        text key_hash
        timestamptz created_at
        timestamptz last_used_at "null"
        timestamptz revoked_at "null"
    }
    equity_snapshots {
        uuid account_id PK, FK
        timestamptz time PK
        numeric balance
        numeric unrealized_pnl
        numeric equity
    }
    orders {
        uuid id PK
        uuid account_id FK
        smallint instrument_id FK
        uuid position_id FK "null"
        text client_order_id "null, unique per account"
        enum position_side
        enum action
        enum type
        enum status
        numeric quantity
        smallint leverage "null, 1 to 20"
        numeric filled_quantity
        numeric limit_price "null"
        numeric trigger_price "null"
        numeric reserved_margin
        text reject_reason "null"
        timestamptz created_at
        timestamptz updated_at
    }
    positions {
        uuid id PK
        uuid account_id FK
        smallint instrument_id FK
        enum side
        enum status
        numeric quantity
        numeric entry_price
        numeric leverage "average of its orders"
        numeric margin
        numeric liquidation_price
        numeric realized_pnl
        timestamptz opened_at
        timestamptz closed_at "null"
    }
    trades {
        uuid id PK
        uuid order_id FK
        uuid position_id FK
        numeric price
        numeric quantity
        enum liquidity
        numeric fee
        numeric realized_pnl
        boolean is_recovered
        timestamptz executed_at
    }
    ledger_entries {
        bigint id PK
        uuid account_id FK
        uuid trade_id FK "null"
        uuid position_id FK "null"
        enum type
        numeric amount
        numeric balance_after
        timestamptz funding_time "null"
        timestamptz created_at
    }
    instruments {
        smallint id PK
        text symbol UK
        numeric price_step
        numeric quantity_step
        numeric min_order_value
        smallint max_leverage
        numeric maker_fee_rate
        numeric taker_fee_rate
        numeric maintenance_margin_rate
        boolean is_active
    }
```

### What the less obvious columns mean

| Column | Meaning |
|---|---|
| `accounts.balance` | All money in the account, including margin in use. Unrealized profit is not included |
| `accounts.last_reset_at` | Statistics count from here. Empty if the account was never reset |
| `api_keys.key_prefix` | The first characters of the key, used to find its row and to recognize the key in the dashboard |
| `orders.position_id` | The position this order opened, added to or closes. Empty until known |
| `orders.leverage` | Chosen for each opening order. Empty for closing orders, which need no margin |
| `orders.reserved_margin` | Money set aside for the part of an opening limit order that is still waiting: margin plus the maker fee. Zero for all other orders |
| `positions.quantity` | What is still open. Zero once the position is closed |
| `positions.leverage` | Average of the orders that opened it, weighted by their value. Closing and funding do not change it |
| `positions.liquidation_price` | Zero means the position cannot be liquidated, for example a 1x long |
| `positions.realized_pnl` | Profit and loss booked so far, before fees and funding |
| `trades.is_recovered` | The fill was applied after an outage, not live |
| `ledger_entries.amount` | Positive adds to the balance, negative takes from it |

### Allowed values

| Column | Values |
|---|---|
| `accounts.status` | `active`, `closed` |
| `orders.position_side`, `positions.side` | `long`, `short` |
| `orders.action` | `open`, `close` |
| `orders.type` | `market`, `limit`, `stop_loss`, `take_profit`, `liquidation` |
| `orders.status` | `pending`, `open`, `partially_filled`, `filled`, `cancelled`, `rejected` |
| `positions.status` | `open`, `closed`, `liquidated` |
| `trades.liquidity` | `maker`, `taker` |
| `ledger_entries.type` | `deposit`, `fee`, `realized_pnl`, `funding`, `reset` |

### Starting values for BTCUSDT

| Column | Value | Source |
|---|---|---|
| `price_step` | 0.10 | Binance API, 2026-12-27 |
| `quantity_step` | 0.001 | Binance API, 2026-12-27 |
| `min_order_value` | 50 USDT | Binance API, 2026-12-27 |
| `max_leverage` | 20 | Our limit. Binance allows more |
| `maker_fee_rate` | 0.0002 (0.02%) | [Binance fee guide](https://www.binance.com/en/support/faq/360033544231), regular user |
| `taker_fee_rate` | 0.0005 (0.05%) | Same |
| `maintenance_margin_rate` | 0.004 (0.4%) | Binance's lowest BTCUSDT tier, for positions up to 300,000 USDT. Latest figure found is from Aug 2025 |

The fee and maintenance rates came from a web search, not from the API, which needs a key for them. Check them on Binance's site when this table is first filled.

## 3. Market data

```mermaid
erDiagram
    instruments ||--o{ candles_1m : has
    instruments ||--o{ mark_candles_1m : has
    instruments ||--o{ funding_rates : has
    instruments ||--o{ market_metrics_5m : has
    instruments ||--o{ order_book_snapshots : has
    instruments ||--o{ engine_checkpoints : has

    candles_1m {
        smallint instrument_id PK, FK
        timestamptz open_time PK
        numeric open
        numeric high
        numeric low
        numeric close
        numeric volume "in BTC"
        numeric quote_volume "in USDT"
        integer trade_count
        numeric taker_buy_volume
        numeric taker_buy_quote_volume
    }
    mark_candles_1m {
        smallint instrument_id PK, FK
        timestamptz open_time PK
        numeric open
        numeric high
        numeric low
        numeric close
    }
    funding_rates {
        smallint instrument_id PK, FK
        timestamptz funding_time PK
        numeric rate
        numeric mark_price "null"
    }
    market_metrics_5m {
        smallint instrument_id PK, FK
        timestamptz time PK
        numeric open_interest "null, in BTC"
        numeric open_interest_value "null, in USDT"
        numeric top_account_ratio "null"
        numeric top_position_ratio "null"
        numeric all_account_ratio "null"
        numeric taker_volume_ratio "null"
    }
    order_book_snapshots {
        smallint instrument_id PK, FK
        timestamptz time PK
        jsonb bids
        jsonb asks
    }
    engine_checkpoints {
        smallint instrument_id PK, FK
        text task PK
        timestamptz last_processed_at
        timestamptz updated_at
    }
    fear_greed {
        date date PK
        smallint value "0 to 100"
        text classification
    }
```

| Table | Notes |
|---|---|
| `candles_1m` | Longer candles and indicators are calculated from this table, not stored |
| `mark_candles_1m` | Needed to replay liquidations after an outage |
| `funding_rates` | Binance reports the time a few milliseconds late, so it is rounded down to the second. Otherwise the same payment from two sources could be saved twice. `mark_price` is empty where Binance has none, as in the oldest rows |
| `market_metrics_5m` | Long/short ratios: top traders by account, top traders by position, all accounts, and taker buy/sell volume. A metric that is missing at the source is saved as empty, never as zero, and filled in if it appears later. A ratio of 10,000 or more is saved as empty too, because it means there was almost nothing to divide by |
| `order_book_snapshots` | `bids` and `asks` are lists of `[price, quantity]`, best price first. Values are strings, to keep them exact |
| `engine_checkpoints` | How far each task got. One row per data task, plus two for trading. `trading` is the last minute in which orders and positions were fully processed. `funding_charges` is the last funding time that was charged |
| `fear_greed` | Covers the whole crypto market, so it has no instrument |

## 4. Rules the database enforces

| # | Rule | How |
|---|---|---|
| 1 | At most one open long and one open short per account and instrument | Unique index on account, instrument and side, only for open positions |
| 2 | A repeated request cannot create a second order | Unique `client_order_id` within an account |
| 3 | Funding is charged once per position and funding time | Unique index on position and funding time, only for funding entries |
| 4 | No duplicate market data | Primary keys on instrument and time |
| 5 | A balance is never negative | Check constraint |
| 6 | Quantities and prices are positive, and leverage is within limits | Check constraints. A closed position may have quantity zero |
| 7 | Trades and ledger entries are never changed | The application's database user has no right to update or delete them. It has no right to delete rows in any table |
| 8 | A limit price belongs only to limit orders, and a trigger price only to stop-loss and take-profit orders | Check constraints |
| 9 | Every opening order has a leverage, and no closing order has one | Check constraint |

Rules the code enforces, covered by tests:

- A balance and its ledger entry change in the same transaction, while the account row is locked.
- The sum of an account's ledger entries always equals its balance.
- Resetting an account adds a `reset` entry and sets `last_reset_at`. Nothing is deleted.

## 5. Indexes beyond keys

| Index | Used for |
|---|---|
| `orders` by status, only for `pending`, `open` and `partially_filled` | The engine finding active orders |
| `orders` by account and creation time | Order history |
| `positions` by account and opening time | Position history |
| `trades` by position and time, and by order | Trade history, profit and loss |
| `ledger_entries` by account and ID | Balance history |

## 6. Size

About 3-4 GB a year, nearly all of it order book snapshots, plus about 1 GB once for history. These are estimates. The real growth is measured in the first week, and data health shows it from then on.

`equity_snapshots` adds one row per account every 5 minutes, about 105,000 a year for each account.
