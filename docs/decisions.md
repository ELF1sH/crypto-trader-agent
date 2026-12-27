# Decisions

**History, not the source of truth.** This is a summary of the design conversation on 2026-12-27, kept to show what was decided and when. The final docs replace it: start with [requirements](requirements.md). If they disagree, the final docs win.

## Status

- All seven diagrams in `backend/docs/diagrams.drawio` are approved. They are now redrawn in Mermaid in the final docs, and the draw.io file is only an archive.
- The final docs are written: `requirements.md` and `tasks.md` in `docs/`, `architecture.md`, `data-model.md`, `trading-rules.md` and `api.md` in `backend/docs/`, and `CLAUDE.md` in the root.
- No code yet, until the user says so.

## Added while writing the final docs

The diagrams did not cover these details, so they were decided while writing and the user has not reviewed them yet:

- **Leverage, reset and closing an account** need an account with no open positions and no unfinished orders.
- **A loss cannot exceed the margin.** If the price jumps so far that closing would cost more than the margin, the position is liquidated instead.
- **Funding** comes from the free balance first, then from the position's margin.
- **Waiting limit orders** reserve the maker fee as well as the margin.
- **The minute in which live prices come back** after an outage is checked again once it has finished.
- **Maintenance margin** is one rate, 0.4%, for every position size.
- **The minimum order value** applies only to opening orders.
- **Live data in the dashboard** goes from the API to the Next.js server over WebSocket, then to the browser as Server-Sent Events, because Next.js route handlers do not support WebSockets.
- **Swagger** is served by the API at `/docs`. It covers REST only.
- **Smaller choices:** equity snapshots every 5 minutes, backups kept for 14 days, only one engine can run at a time, open interest and ratio columns may be empty.

## Scope

- Monorepo: a simulated BTC futures exchange (backend), Postgres, and a Next.js dashboard.
- No real trading. Live market only, no replay of the past.
- One asset for now: BTC, using Binance's BTCUSDT perpetual future. More assets may come later.
- AI agents will be a separate service later. Nothing agent-specific in this phase.
- Single human user, who is the admin.

## Market data

- Main source: Binance public APIs, no key needed. Bybit and OKX are possible backups.
- Fear & Greed index from alternative.me (a separate free API, one value a day).
- Store: 1-minute candles (last price and mark price), funding, open interest, long/short ratios, and one 20-level order book snapshot every 10 seconds.
- Do not store: raw best-bid/ask updates or individual Binance trades. Live prices and the order book stay in memory.
- Load the available history once. Binance archives have candles from 31 Dec 2019, mark price candles and funding from Jan 2020, and open interest and ratios from Sep 2020. The REST API adds candles and funding from Sep 2019 and mark price candles from Dec 2019. Fear & Greed goes back to Feb 2018.
- Estimated size: 3-4 GB a year, plus about 1 GB once for history.
- The backend calculates a small set of indicators, such as RSI and moving averages.

### Tested on 2026-12-27, from the user's Mac

- REST limit: 2,400 request weight per minute.
- WebSocket paths are split. `wss://fstream.binance.com/public` sent order book and best bid/ask; `/market` sent trades, candles and mark price. The old address without a path silently sent no trades, candles or mark price.
- BTCUSDT rules: price step 0.10, quantity step 0.001, minimum order value 50 USDT.
- Bulk archives: `https://data.binance.vision`. Coarse order book depth is available from Jan 2023.
- The liquidation stream sent nothing in a 20-second test, and the archive had no file for the day checked.
- Not checked: access from the Windows PC.

### Data flow (page 3 of the diagrams)

- Candles are saved from the live stream when each minute finishes. Mark price candles, open interest and ratios, funding, and Fear & Greed are fetched on a schedule.
- On every restart and once an hour, the engine looks for gaps and downloads what is missing.
- Saving the same data twice never creates duplicates.
- Order book snapshots cannot be recovered after an outage. Open interest and ratios are available from REST for only about a month (a 45-day-old request was refused), so after a longer outage the history loader must be run again.

## Trading rules

- Orders: market, limit, stop-loss, take-profit.
- Leverage: up to 20x, set per account. Isolated margin.
- An account can hold a long and a short at the same time, at most one of each. A repeated order in the same direction adds to the position and averages the entry price.
- Real fees, funding payments and liquidation. Fills are priced from the live order book.
- Starting balance: 10,000 USDT, configurable. A reset keeps the old history.
- Accounts' own orders and trades are kept forever.

## Data model (page 2 of the diagrams, approved)

- Every balance change is a ledger entry, saved in the same transaction as the new balance.
- Liquidation is checked against the mark price, so mark price candles are stored for outage recovery.
- Resetting an account adds a ledger entry and sets `last_reset_at`; nothing is deleted.
- Open interest and ratios are stored every 5 minutes, in one table.
- Longer candles and indicators are calculated from 1-minute candles, not stored.
- The admin key is in server configuration, not in the database.

### Order handling (pages 4 and 5 of the diagrams, approved)

- The API saves a new order as `pending` and answers right away. The result arrives over WebSocket. `pending` was added to the order statuses after the ER diagram was approved.
- Only the engine changes balances and positions. The API may cancel an unfilled order. Both lock the account first.
- Sending the same `client_order_id` twice returns the first order.
- The engine also looks for pending orders every few seconds, in case a notification is lost.
- Market orders fill through the 20 stored book levels; any rest is cancelled. A waiting limit order fills at its own price with the maker fee.
- Stop-loss and take-profit are triggered by the last price, liquidation by the mark price.
- Liquidation closes the whole position and loses its whole margin. The rest of the account is not touched.
- When a position closes, its waiting stop-loss and take-profit orders are cancelled.

## Outages

- On restart, download the missed candles and apply any stop-loss, take-profit, limit order, liquidation or funding that would have happened.
- If one candle hits both stop-loss and take-profit, assume the stop-loss came first.
- Reject new orders while price data is stale.

Details from page 6 of the diagrams, approved:

- Stale means no price for 10 seconds. Cancelling and reading data still work.
- Orders still `pending` when the engine comes back are rejected, because their price is out of date.
- Missed minutes are replayed oldest first. Order within a minute: funding, stop-loss, liquidation, take-profit, limit orders.
- A stop-loss fills at its trigger price, or at the minute's opening price if that is worse. Take-profit and limit orders fill at their own price. Normal fees apply.
- An order placed during a minute is checked from the next minute on.
- Each replayed minute is saved together with its checkpoint, so nothing is applied twice.

## Access

- One API key per account. It can read and trade only on that account.
- The admin sees everything. No real login; admin credentials are configured on the Next.js server. Proposed: in `.env`, not in code.
- API: REST and WebSocket. MCP perhaps later.

## Dashboard (proposed, no objections)

- Live chart and market stats, account switcher with side-by-side comparison, manual order form, positions, trade history, balance over time, data collection health.

## Hosting

- A separate Windows PC running 24/7 with Docker and about 50 GB free. Some outages are expected. The user says Binance will be available there.

## Engineering quality

The user requires production-level code, good architecture and an ORM. Proposed to meet that, no objections so far:

- Python with FastAPI. One codebase, two processes:
  - Engine: connects to Binance, keeps the latest price and order book in memory, saves market data, fills orders, handles stop-losses and liquidations.
  - API: serves data from Postgres and accepts new orders.
- The two processes communicate through Postgres (`LISTEN/NOTIFY`). No Redis: Postgres is the only persistent store.
- Trading rules in plain Python, separate from the database, API and Binance code. Layers (page 7 of the diagrams, approved): entry points (`api`, `engine`, `history_loader`), `services`, `domain`, `adapters`, wired together in `bootstrap`. Allowed imports are checked on every push.
- SQLAlchemy, Alembic, plain Postgres.
- Exact decimals for money, transactional balance changes, and a ledger.
- uv, Ruff, strict type checking, pytest against a real Postgres, checks on every push.
- Structured logs, health checks, automatic reconnection, database backups.
- FastAPI, SQLAlchemy, asyncpg, import-linter and Next.js were checked against current docs on 2026-12-27, for the features the design uses.
