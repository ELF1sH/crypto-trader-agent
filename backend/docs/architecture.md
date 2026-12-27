# Architecture

How the system is split up, how data moves through it, and how it recovers from outages. For what it must do, see [requirements](../../docs/requirements.md).

## 1. Overview

Everything runs in Docker Compose on one Windows PC.

```mermaid
flowchart LR
    admin["Admin<br/>Web browser"]
    clients["API clients<br/>One key per account"]

    subgraph pc["Windows PC, Docker Compose"]
        dash["Dashboard<br/>Next.js, keeps the admin key"]
        api["API process<br/>FastAPI"]
        engine["Engine process<br/>Live prices in memory"]
        loader["History loader<br/>Run once"]
        backup["Backups<br/>Nightly dump"]
        db[("PostgreSQL<br/>The only persistent store")]
    end

    subgraph ext["External sources, free, no key"]
        ws["Binance WebSocket<br/>Live prices, book, candles"]
        rest["Binance REST<br/>Funding, open interest, missed data"]
        fng["alternative.me<br/>Fear & Greed, once a day"]
        arch["Binance archives<br/>History from 2020"]
    end

    admin -->|"HTTP, home network"| dash
    dash -->|"REST + WebSocket, admin key"| api
    clients -->|"REST + WebSocket, account key"| api
    api <-->|"SQL"| db
    engine <-->|"SQL"| db
    api <-.->|"NOTIFY"| db
    engine <-.->|"NOTIFY"| db
    ws --> engine
    rest --> engine
    fng --> engine
    rest --> loader
    fng --> loader
    arch --> loader
    loader --> db
    db --> backup
```

Solid lines are requests or data. Dotted lines are Postgres notifications.

| Part | Job |
|---|---|
| **Engine** | The only process that connects to Binance while running. Keeps live prices and the order book in memory, saves market data, fills orders, checks stop-losses, take-profits and liquidations, charges funding, recovers after outages |
| **API** | Checks keys and account access, accepts and cancels orders, manages accounts, serves data, calculates indicators, sends live updates |
| **History loader** | A one-time command that loads all available history. Safe to run again |
| **Backups** | A full database dump once a day, to a folder on the PC outside Docker. Only the newest one is kept |
| **Dashboard** | The admin's website. Talks only to the API |

### Why it is built this way

- **Two backend processes, one codebase.** Restarting the API never interrupts data collection or trading.
- **Only one engine may run.** It takes a Postgres advisory lock on start. A second copy exits instead of filling orders twice.
- **No Redis.** Live prices are needed only inside the engine, where memory is faster. Everything else must survive a restart, so it belongs in Postgres. Notifications between the processes also go through Postgres.

## 2. How the processes talk

Notifications only say that something changed. The data itself is always read from Postgres, so a lost notification loses nothing. The market tick is the exception: it carries the prices, and the next one comes a second later.

| Channel | From → to | Content |
|---|---|---|
| `order_created` | API → engine | Order ID |
| `order_cancelled` | API → engine | Order ID |
| `account_updated` | Engine or API → API | Account ID, and the IDs of changed orders and positions |
| `candle_saved` | Engine → API | Instrument and candle time |
| `engine_status` | Engine → API | `live`, `stale` or `recovering` |
| `market_tick` | Engine → API | Last price, mark price and 20-level book, about once a second |

- Postgres delivers a notification only when its transaction commits, so a reader never sees half-saved data.
- A notification must be [shorter than 8,000 bytes](https://www.postgresql.org/docs/current/sql-notify.html). A 20-level book fits if it is written compactly, and a test guards the size.
- Each process keeps one separate connection for listening. If it drops, the process reconnects and reads the current state again.
- The engine also looks for `pending` orders every 3 seconds, in case a notification was lost.

### Live data in the dashboard

The browser must never receive the admin key, so it cannot connect to the API's WebSocket itself. Next.js route handlers [do not support WebSockets](https://github.com/vercel/next.js/blob/canary/docs/01-app/02-guides/backend-for-frontend.mdx), but they can stream a response. So:

```mermaid
flowchart LR
    api["API process"] -->|"WebSocket, admin key"| next["Next.js server"]
    next -->|"Server-Sent Events"| browser["Browser"]
    browser -->|"HTTP: orders, account changes"| next
    next -->|"REST, admin key"| api
```

There is no login, so the Next.js server must also check the `Origin` header on every request that changes something. Otherwise another website open in the same browser could send orders.

## 3. Market data flow

```mermaid
flowchart LR
    subgraph live["Live, Binance WebSocket"]
        t["Trades"]
        m["Mark price"]
        b["Order book, 20 levels"]
        k["1-minute candles"]
    end

    subgraph sched["On a schedule"]
        mk["Mark price candles<br/>Every minute"]
        oi["Open interest, ratios<br/>Every 5 minutes"]
        fr["Funding rate<br/>After each funding time"]
        fg["Fear & Greed<br/>Once a day"]
        gap["Gap check<br/>On restart and every hour"]
    end

    subgraph once["Once, history loader"]
        ar["Binance archives"]
        er["Earlier history from REST"]
    end

    mem["Engine memory<br/>Latest price, mark price, book"]
    db[("PostgreSQL")]
    core["Engine: trading core, funding, recovery"]
    api["API process"]
    users["Dashboard and API clients"]

    t --> mem
    m --> mem
    b --> mem
    mem -->|"Every 10 seconds: book snapshot"| db
    k -->|"Only finished candles"| db
    mk --> db
    oi --> db
    fr --> db
    fg --> db
    gap --> db
    ar --> db
    er --> db
    mem -->|"Every update"| core
    mem -.->|"About once a second"| api
    db --> core
    db --> api
    api --> users
```

| Data | Source | Table | Rows a day |
|---|---|---|---|
| Order book snapshot | WebSocket | `order_book_snapshots` | 8,640 |
| Candles | WebSocket | `candles_1m` | 1,440 |
| Mark price candles | REST | `mark_candles_1m` | 1,440 |
| Open interest, ratios | REST | `market_metrics_5m` | 288 |
| Funding rate | REST | `funding_rates` | 3 |
| Fear & Greed | alternative.me | `fear_greed` | 1 |

Rules:

- **Progress.** Each task records how far it got in `engine_checkpoints`, together with the data it saved.
- **No duplicates.** Inserts skip rows that already exist.
- **Gap check.** On every restart and once an hour, the engine looks for missing rows and downloads them. It covers every table except `order_book_snapshots`.
- **History sources.** Archives cover candles from 31 Dec 2019, mark price candles and funding from Jan 2020, and open interest and ratios from Sep 2020. REST adds candles and funding from Sep 2019 and mark price candles from Dec 2019. Archive checksums are verified.
- **Long outages.** Binance REST gives open interest and ratios for only about the last month. After a longer outage, run the history loader again.

### Binance facts, tested on 2026-12-27

- REST allows 2,400 request weight a minute. The client tracks its use and slows down before the limit.
- WebSocket addresses are split. `wss://fstream.binance.com/public` sent the order book and best bid/ask. `/market` sent trades, candles and mark price. The old address without a path silently sent no trades, candles or mark price, so the client must treat a silent stream as an error.
- Archives are at `https://data.binance.vision`.
- All of this was tested from the Mac, not from the Windows PC.

## 4. Outage recovery

The same recovery runs after the PC, the engine or the internet was down. Fill prices are defined in [trading rules, section 9](trading-rules.md#9-recovery-after-an-outage).

```mermaid
flowchart TD
    stop["Live prices stop"] --> stale["After 10 seconds: reject new orders<br/>Cancelling and reading still work"]
    stale --> back["Engine starts, or Binance is reachable again"]
    back --> keep["Status: recovering<br/>Keep rejecting new orders"]
    keep --> pend["Reject orders left pending<br/>Reason: engine_offline"]
    pend --> last["Find the last processed minute"]
    last --> down["Download missed candles, mark price candles, funding"]
    down --> all{"All downloaded?"}
    all -->|"No"| wait["Wait, then retry"]
    wait --> down
    all -->|"Yes"| next["Take the next missed minute"]
    next --> s1["1. Funding"]
    s1 --> s2["2. Stop-loss"]
    s2 --> s3["3. Liquidation"]
    s3 --> s4["4. Take-profit"]
    s4 --> s5["5. Limit orders"]
    s5 --> save["Save all changes and the checkpoint<br/>in one transaction"]
    save --> more{"More missed minutes?"}
    more -->|"Yes"| next
    more -->|"No"| live["Open live streams<br/>Wait for fresh prices and book"]
    live --> check["Check orders and positions once against live prices"]
    check --> accept["Status: live<br/>Accept new orders"]
    accept --> tell["Notify clients, with the list of recovered trades"]
```

- **Why this order.** If one minute reached both the stop-loss and the take-profit, we cannot know which came first, so we assume the worse one. Stop-loss comes before liquidation because the price normally passes it first.
- **Nothing is applied twice.** Each minute and its checkpoint are saved together. If the engine stops during recovery, it continues from the last saved minute. The database also refuses a second funding charge for the same position and time.
- **The last minutes.** Minutes that finish during recovery are replayed too. The minute in which live prices come back is checked again once it has finished, so a price reached just before the reconnection is not missed.

## 5. Code structure

```mermaid
flowchart TD
    subgraph entry["Entry points: the programs we start"]
        e1["api"]
        e2["engine"]
        e3["history_loader"]
    end
    boot["bootstrap<br/>Connects adapters to services"]
    subgraph services["services: what the system can do"]
        s["trading, accounts, market data, recovery"]
        i["Interfaces: storage, market data source,<br/>notifications, clock"]
    end
    domain["domain: trading rules in plain Python"]
    subgraph adapters["adapters: connections to the outside"]
        a1["db"]
        a2["notifications"]
        a3["binance"]
        a4["fear_greed"]
    end

    entry --> services
    entry --> boot
    boot --> adapters
    boot --> services
    services --> domain
    adapters -.->|"implement"| i
    adapters --> domain
```

Arrows show the only allowed imports.

```text
backend/
  src/exchange/
    api/              FastAPI routes, WebSocket, API key check
    engine/           live loop, live prices in memory, schedule
    history_loader/   one-time command
    services/         trading, accounts, market data, recovery, interfaces
    domain/           fills, fees, margin, liquidation, positions, indicators
    adapters/
      db/             SQLAlchemy tables and queries
      notifications/  Postgres LISTEN/NOTIFY
      binance/        WebSocket, REST, archives
      fear_greed/     REST
    bootstrap.py
    config.py
  migrations/
  tests/
    unit/             domain and services, no database or network
    integration/      adapters against a real Postgres and recorded Binance responses
    api/              full requests, including account isolation
  docs/
  pyproject.toml
  Dockerfile
```

Rules, checked automatically on every push:

1. Only the arrows above are allowed. Any other import fails the check.
2. `domain` never touches the database, the network or the system clock. It gets values and returns results.
3. `services` never mention FastAPI, SQLAlchemy or Binance.
4. `api`, `engine` and `history_loader` never import each other. They share code only through `services`.
5. Another exchange means a new adapter. Another Binance futures asset means a new row in `instruments`. The trading rules do not change.

## 6. Tools

| Job | Tool |
|---|---|
| API | FastAPI, which also generates the Swagger page |
| Database access | SQLAlchemy with its asyncio support and the asyncpg driver |
| Migrations | Alembic |
| Listening for notifications | asyncpg listeners, on a separate connection |
| Dependencies | uv |
| Linting and formatting | Ruff |
| Import rules | import-linter (`layers` and `forbidden` contracts) |
| Type checking | A strict type checker, mypy or Pyright. Chosen in the first backend task |
| Tests | pytest, with a real Postgres for database tests |
| Dashboard | Next.js with TypeScript |

FastAPI, SQLAlchemy, asyncpg, import-linter and Next.js were checked against their current docs on 2026-12-27 for the features used here. Versions are pinned when the project is set up. Check the current docs again before writing code against any of these tools.

## 7. Configuration and operations

- **Configuration** comes from environment variables, listed in a committed `.env.example`. The real `.env` is never committed.
- **Admin key.** The same value is set for the API and for the Next.js server.
- **Containers** restart automatically. Migrations run before the API and the engine start.
- **Health.** The API and the engine each have a health check for Docker. The engine is unhealthy if its main loop stops, not when Binance is down, because a restart would not fix that.
- **Logs** are structured JSON, with order and account IDs. API keys are never logged.
- **Backups** run once a night and contain the whole database. They are written with `pg_dump` to a normal folder on the PC, outside Docker. Only one backup is kept: the new one is written to a temporary file first, and replaces the old one only after it has finished and can be read. If a backup fails, the old one stays and the error is logged.
- **Time.** Everything is stored and sent in UTC. The PC's clock must be synchronized, because the 10-second limit depends on it.
