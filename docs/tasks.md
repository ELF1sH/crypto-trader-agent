# Tasks

Build order for this phase. Each task ends with something that can be checked. IDs in brackets point to [requirements](requirements.md).

**Status:** stages 1 to 8 were built on 2026-12-27 on the owner's Mac. A ticked task has passed its check. An open one says what is still missing. Stages 0 and 9 have not been started, and wait for the owner.

Tasks inside a stage are in order. Stages 3 and 4 can run at the same time.

## Stage 0. Check the Windows PC

- [ ] **0.1 Test Binance access from the Windows PC.** REST, WebSocket and archives, plus alternative.me.
  *Done when:* each one answers from inside a Docker container on that PC. If Binance is blocked, stop and choose another source first.
- [ ] **0.2 Prepare the PC.** Sleep off, Docker starts with Windows, clock synchronized.
  *Done when:* a test container is running again after a reboot. If Docker needs someone to sign in to Windows first, that is written down and solved.

## Stage 1. Project setup

- [x] **1.1 Backend project.** uv, Ruff, strict type checking, pytest, import rules, folders from [architecture](../backend/docs/architecture.md#5-code-structure). [Q1, Q4]
  *Done when:* all checks pass on an empty project, and a forbidden import makes them fail.
- [x] **1.2 Docker Compose.** Postgres, API and engine containers, `.env.example`, health checks. [O1, O4]
  *Done when:* one command starts everything, and the health checks are green.
- [x] **1.3 Checks on every push.** [Q4]
  *Done when:* a push runs linting, types, import rules and tests against a real Postgres.

## Stage 2. Trading rules and database

- [x] **2.1 Domain: fills, fees, margin, profit and loss, liquidation, funding.** Plain Python, following [trading rules](../backend/docs/trading-rules.md). [Q1, Q2, T1-T4]
  *Done when:* unit tests cover every formula and the worked example. Randomized tests confirm that the free balance never goes below zero because of a trade, and that a position never loses more than its margin.
- [x] **2.2 Domain: order and position states.** [T1, T3]
  *Done when:* every allowed change is tested, and every other change is refused.
- [x] **2.3 Database schema.** All 15 tables, constraints and indexes from the [data model](../backend/docs/data-model.md), as a migration. [Q3, T8]
  *Done when:* the migration runs up and down on an empty Postgres, and tests show that each database rule refuses bad data.

## Stage 3. Market data

- [ ] **3.1 Binance client.** WebSocket with automatic reconnection, REST with request limits, silent streams treated as errors. [M2]
  *Done when:* it survives a cut connection in a test, and has run live for 24 hours without a gap in candles.
  *Still open:* the 24 hours. The cut connection is tested.
- [ ] **3.2 Saving live data.** Candles, mark price candles, book snapshots, open interest, ratios, funding, Fear & Greed. [M3, M4]
  *Done when:* after 24 hours, row counts match the [expected numbers](../backend/docs/architecture.md#3-market-data-flow).
  *Still open:* the 24 hours.
- [x] **3.3 Gap check.** [M2]
  *Done when:* rows deleted by hand come back within an hour.
- [x] **3.4 History loader.** Archives first, then REST for earlier data. [M1]
  *Done when:* all history is loaded, there are no unexplained gaps, and a second run adds nothing.
  *Result:* 3.8 million minutes since 8 Sep 2019, about 1.1 GB, in 9 minutes. What is missing is also missing at Binance: 1 minute of candles, 53 minutes of mark price candles, and open interest and ratios on 74 days.

## Stage 4. Accounts and API basics

- [x] **4.1 Accounts and API keys.** Create, rename, reset, close, leverage, keys. [C1-C3, A4]
  *Done when:* every action works through the API, and the ledger adds up after a reset.
- [x] **4.2 Access control.** [A1]
  *Done when:* an automated test calls every account endpoint with another account's key and always gets `404`.
- [x] **4.3 Swagger.** Descriptions and examples for every endpoint, Authorize button. [Q5]
  *Done when:* every REST endpoint can be tried from `/docs`.

## Stage 5. Serving market data

Needs stage 3 and tasks 4.1-4.2.

- [x] **5.1 Market endpoints.** Including longer candles and indicators. [M5]
  *Done when:* longer candles match Binance's own for a sample week, and indicators match a trusted library.
- [x] **5.2 WebSocket.** Market, status and account channels. [A1]
  *Done when:* the ticker arrives about once a second, and subscribing to another account is refused.
- [x] **5.3 Data health.** [D7]
  *Done when:* stopping the engine shows `stale` within 11 seconds.

## Stage 6. Live trading

- [x] **6.1 Placing and cancelling orders.** The whole path from the API to the result. [T1, T5, T7]
  *Done when:* market and limit orders fill against the live book, the same `client_order_id` never creates two orders, and a test that cancels and fills at the same moment always ends in one valid state. After every test, the ledger adds up to the balance.
- [ ] **6.2 Stop-loss, take-profit and liquidation.** [T1, T4]
  *Done when:* each one fires in a test with scripted prices, and once against live prices.
  *Still open:* a liquidation against live prices. Stop-loss and take-profit have fired live, and all three are tested with scripted prices.
- [ ] **6.3 Funding.** [T4]
  *Done when:* a position held over a real funding time is charged once, with the right amount.
  *Still open:* a real funding time. It is tested with scripted ones.
- [x] **6.4 Equity snapshots and statistics.** [C4]
  *Done when:* the statistics match a calculation by hand for a test account.

## Stage 7. Outage recovery

- [x] **7.1 Replay of missed minutes.** [T6]
  *Done when:* tests cover every step and price rule in [trading rules, section 9](../backend/docs/trading-rules.md#9-recovery-after-an-outage), including a crash in the middle of recovery.
- [ ] **7.2 Real outage test.** [T6, O2]
  *Done when:* the engine is stopped for an hour with open positions and orders, and afterwards every result matches the candles.
  *Still open:* the full hour. A 7-minute outage with 2 positions and 9 waiting orders matched the candles in every trade.

## Stage 8. Dashboard

- [x] **8.1 Next.js project.** Server-side connection to the API, live updates to the browser, `Origin` check. [A2, A3]
  *Done when:* live prices show in the browser, the admin key appears nowhere in what the browser receives, and a request from another site is refused.
- [x] **8.2 Market page.** Chart, indicators, market stats, data health. [D1, D2, D7]
  *Done when:* it stays correct for an hour, including a restart of the API.
  *Checked:* for 61 minutes, no wrong price was shown as live, and at the end every candle matched the API. The screen was off for 8 of those minutes, so the page paused, then came back by itself.
- [x] **8.3 Account pages.** Positions, orders, history, balance chart, management, comparison. [D3, D5, D6]
  *Done when:* everything the API offers for accounts can be done here.
- [x] **8.4 Order form.** [D4]
  *Done when:* every order type can be placed and cancelled, and rejections show a clear reason.

## Stage 9. Going live on the PC

- [ ] **9.1 Install on the Windows PC.** Reachable only on the home network. [O1, O2, A3]
  *Done when:* it comes back by itself after a reboot and after pulling the network cable.
- [ ] **9.2 Backups.** [O3]
  *Done when:* a nightly backup has been restored into an empty database, and the balances match. A new backup replaces the old one, and a failed backup leaves the old one in place.
- [ ] **9.3 One week of running.** [M4]
  *Done when:* there are no unexplained gaps or errors, and measured growth is close to 3-4 GB a year.

## Later, not in this phase

- AI agents as a separate service.
- An MCP server on top of the API.
- More assets.
- Bybit or OKX as backup data sources.
- Higher maintenance rates for large positions.
- Attaching a stop-loss and take-profit to an opening order.
