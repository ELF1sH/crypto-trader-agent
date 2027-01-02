# Dashboard

The admin's website: live market, trading by hand, and every account next to the others. Next.js, TypeScript, shadcn/ui, TradingView Lightweight Charts.

## Run it

It starts with everything else, from the project folder:

```bash
docker compose up -d --build --wait
```

Then open http://localhost:3000.

**There is no login.** Whoever can open the dashboard can see and change everything. It is reachable only from this computer until `DASHBOARD_ADDRESS` in `.env` says otherwise. Never make it reachable from the internet.

To open it from other devices at home, set these in `.env` and start again:

| Setting             | Value                                                                |
| ------------------- | -------------------------------------------------------------------- |
| `DASHBOARD_ADDRESS` | The PC's address on the home network, such as `192.168.1.20`         |
| `DASHBOARD_HOSTS`   | Only if you open it by a name instead of an address, such as `my-pc` |

## Pages

| Page        | What it is for                                                                             |
| ----------- | ------------------------------------------------------------------------------------------ |
| Market      | Chart with indicators, order book, funding, open interest, long/short ratios, Fear & Greed |
| Trade       | Order form, order book, open positions and waiting orders of one account                   |
| Accounts    | All accounts side by side. Each one has its history, results, API keys and settings        |
| Data health | Age and gaps of the stored data, database size, free disk space                            |

- **Your own account.** Mark one account as yours, when you create it or in its settings. Orders on any other account need a confirmation, because they would mix into an agent's results. Only the browser remembers this choice.
- **Leverage** is chosen for each opening order, from 1x to 20x. The form starts at 1x. Adding to a position with a different leverage gives the position the average of both.
- **All times are UTC**, the same as in the API and the logs.
- **Estimates in the order form** use the same rules as the engine, but the price can move before the order arrives. The engine's result always replaces them.

## Work on it

Node 24 is needed. The API must be running, and `.env` in the project folder must be filled in.

```bash
npm install
npm run dev
```

| Check  | Command            |
| ------ | ------------------ |
| Format | `npm run prettier` |
| Lint   | `npm run lint`     |
| Types  | `npm run tsc`      |
| Tests  | `npm test`         |

The same checks run on GitHub for every push.

**After a change to the API**, run `npm run api-types`. It makes the TypeScript types from the backend's code, so a changed field shows up as a type error. GitHub refuses types that are out of date.

## How it is built

```mermaid
flowchart LR
    subgraph browser["Browser"]
        pages["Pages"]
        cache["Query cache"]
        live["Live connection"]
    end
    subgraph next["Next.js server, keeps the admin key"]
        guard["Guard"]
        relay["/api/v1: passes requests on"]
        stream["/api/live: passes messages on"]
    end
    api["Exchange API"]

    pages <--> cache
    cache -->|"HTTP"| guard
    live -->|"Server-Sent Events"| guard
    guard --> relay
    guard --> stream
    relay -->|"REST"| api
    stream <-->|"WebSocket"| api
    live -->|"Writes every message"| cache
```

| Folder              | Content                                                                                          |
| ------------------- | ------------------------------------------------------------------------------------------------ |
| `src/app`           | Pages and the server's addresses                                                                 |
| `src/server`        | Everything that knows the admin key. The build fails if a page imports it                        |
| `src/lib/api`       | Requests, and the types generated from the API                                                   |
| `src/lib/live`      | The live connection. Messages go into the query cache, so pages do not care where data came from |
| `src/lib/trading`   | The order form's rules, without its looks                                                        |
| `src/components/ui` | shadcn/ui base components                                                                        |
| `src/components`    | Everything else on the pages                                                                     |

- **The guard** runs before every request to the exchange. It refuses other websites, and addresses that are not ours. The second rule stops a website from pointing its own domain at this computer.
- **Placing an order** gives it an ID of its own. If the answer is lost, the same order is sent again with the same ID, so it can never be placed twice.
- **Orders are accepted only while the page is live.** Without a connection, or with stale prices, the order button is off.
- **Hidden tabs** stop their live connection after a minute. Browsers allow only six connections to one address, so forgotten tabs would block the others.
- **Money is calculated with `Decimal`** from `src/lib/decimal.ts`. Plain numbers are only for drawing charts.
- **Account colors** go to open accounts in the order they were created. There are six that color-blind people can tell apart, and further accounts are gray.
