# Requirements

What we are building, and how we will know it works. Last updated 2026-12-27.

| Document | What it covers |
|---|---|
| This file | Scope, features and limits |
| [Tasks](tasks.md) | Build order, with a "done when" for each step |
| [Architecture](../backend/docs/architecture.md) | Processes, data flow, outage recovery, code structure |
| [Data model](../backend/docs/data-model.md) | Tables and data rules |
| [Trading rules](../backend/docs/trading-rules.md) | Order handling and exact formulas |
| [API](../backend/docs/api.md) | REST, WebSocket and Swagger |

## 1. Goal

A simulated BTC futures exchange. It uses real market data from Binance, but all money and trades are fake. AI agents will trade on it later, as a separate service.

This phase has three parts, in one repository:

1. **Backend:** collects market data, runs the simulated trading, and serves both through an API.
2. **Postgres:** the only persistent store.
3. **Dashboard:** a basic Next.js site for watching the market, managing accounts and testing the backend.

### Not in this phase

- Real trading, or any connection to a real exchange account.
- AI agents, or anything specific to them.
- Replaying past markets. Trading is live only.
- Assets other than BTC. The design allows for more later.
- An MCP server.
- User sign-up or login.

## 2. Users and access

| Who | Access |
|---|---|
| Admin (one person, the owner) | Sees and controls every account |
| API client (later, an agent) | Uses one API key, tied to one account. Can read market data, and read and trade only on that account |

- **A1.** One account can never read or change another account's data. An automated test covers every account endpoint and the WebSocket.
- **A2.** The dashboard has no login page. Its server holds the admin key in `.env`. The key is never in the code, in git or in the browser.
- **A3.** The dashboard is reachable only on the home network. Anyone who can open it has admin access, so it must not be exposed to the internet.
- **A4.** The database stores only a hash of each account's API key. The full key is shown once, when it is created.

## 3. Market data

Source: Binance's BTCUSDT perpetual future (public, no key needed), plus the Fear & Greed index from alternative.me.

| Data | How often | Stored | History available |
|---|---|---|---|
| Last price, mark price, 20-level order book | Live | No, memory only | None |
| 1-minute candles (last price) | Every minute | Yes | From Sep 2019 |
| 1-minute candles (mark price) | Every minute | Yes | From Dec 2019 |
| Order book snapshot, 20 levels | Every 10 seconds | Yes | None |
| Open interest and long/short ratios | Every 5 minutes | Yes | From Sep 2020 |
| Funding rate | After each funding time | Yes | From Sep 2019 |
| Fear & Greed | Once a day | Yes | From Feb 2018 |

- **M1.** All available history is loaded once, by a separate command that can be safely run again.
- **M2.** After any outage, missing data is found and downloaded automatically. Two exceptions: order book snapshots are lost for good, and open interest and ratios can be refilled automatically for only about a month.
- **M3.** Saving the same data twice never creates duplicates.
- **M4.** Individual Binance trades, every order book change and unfinished candles are not stored. This keeps growth at an estimated 3-4 GB a year, plus about 1 GB once for history.
- **M5.** The backend calculates longer candles and a small set of indicators, so every client sees the same numbers.

## 4. Trading

Exact rules and formulas are in [trading rules](../backend/docs/trading-rules.md).

- **T1.** Order types: market, limit, stop-loss and take-profit.
- **T2.** Leverage from 1x to 20x, chosen for each opening order. An account has no leverage setting. Margin is isolated: a position can lose only its own margin, plus the fees and funding it paid.
- **T3.** An account can hold one long and one short at the same time. Another order in the same direction adds to the position and averages its entry price and leverage.
- **T4.** Fees, funding and liquidation follow real rates and prices. Fills use the live order book.
- **T5.** New orders are rejected while prices are stale, meaning older than 10 seconds.
- **T6.** After an outage, everything that would have happened to open orders and positions is applied, minute by minute.
- **T7.** Every balance change is recorded in a ledger. The entries always add up to the balance.
- **T8.** Orders, trades and ledger entries are kept forever.

## 5. Accounts

- **C1.** The admin can create any number of accounts. The starting balance is 10,000 USDT unless changed.
- **C2.** The admin can reset an account to its starting balance. Its old history stays.
- **C3.** The admin can create and revoke API keys for each account.
- **C4.** Each account has statistics: balance over time, return, profit and loss, fees, funding, win rate and largest drop.

## 6. Dashboard

- **D1.** Live BTC chart with a choice of interval and indicators.
- **D2.** Market stats: last and mark price, funding, open interest, long/short ratios, Fear & Greed.
- **D3.** Account switcher, and a side-by-side comparison of accounts.
- **D4.** Manual order form for every order type, with a choice of leverage, and cancel and close buttons.
- **D5.** Open positions, waiting orders, trade history and balance over time.
- **D6.** Account management: create, reset, manage API keys.
- **D7.** Data health: how old each kind of data is, and whether the system is live, stale or recovering.

## 7. Running it

- **O1.** Runs 24/7 in Docker Compose on a Windows PC with about 50 GB free.
- **O2.** Starts again by itself after a crash or reboot, and recovers without manual steps.
- **O3.** Makes one full database backup every night, to a folder on the PC outside Docker. The new backup replaces the old one. Restoring from a backup has been tested.
- **O4.** Has structured logs and health checks. API keys never appear in logs.

## 8. Code quality

The backend is a long-lived production service, not a prototype.

- **Q1.** Trading rules are plain Python, separate from the database, the API and Binance.
- **Q2.** Money, prices and quantities use exact decimals, never floats.
- **Q3.** Data access goes through an ORM, and the schema changes only through migrations.
- **Q4.** Linting, strict type checks, import rules and tests run on every push. Database tests use a real Postgres.
- **Q5.** The REST API has Swagger documentation, generated from the code.

## 9. Known risks

| Risk | What we do about it |
|---|---|
| Binance is not reachable from the Windows PC. It was tested only from the Mac | First task: test it there before building anything |
| Binance changes or blocks its public API | Binance code sits behind an interface. Bybit and OKX also responded without a key and could be backups |
| The PC sleeps, or restarts for updates | Turn off sleep, start Docker automatically, and recover on start |
| The disk fills up | Data health shows database size and free space |
| The PC's disk fails | The backup is on the same PC, so it would be lost too. Copy it to another device if the history matters |
| Data is damaged or deleted by mistake, and nobody notices before the next backup | Accepted: only one backup is kept, so the good copy would be replaced |
