# Crypto trader agent

A simulated BTC futures exchange: real Binance market data, fake money. Python backend, Postgres, Next.js dashboard. AI agents will be a separate service later.

**Status:** the backend is built (stages 1 to 7 in `docs/tasks.md`). The dashboard and the installation on the Windows PC are not started. Do not start them until the user says so.

## Read first

| Before working on | Read |
|---|---|
| Anything | `docs/requirements.md`, and the current task in `docs/tasks.md` |
| Backend structure, data collection, recovery | `backend/docs/architecture.md` |
| Tables or queries | `backend/docs/data-model.md` |
| Orders, positions, money | `backend/docs/trading-rules.md` |
| Endpoints, WebSocket, dashboard data | `backend/docs/api.md` |

These files are the source of truth. If code has to differ from them, update the file in the same change and tell the user. `docs/decisions.md` and `backend/docs/diagrams.drawio` are history: do not update them.

## Rules that must not be broken

- Never connect to a real trading account or place a real order.
- Money, prices and quantities are `Decimal`. Never use floats for them.
- Lock the account row before changing anything on an account.
- A balance and its ledger entry change in the same transaction.
- Only the engine changes the balances and positions of a trading account. The API only creates accounts and resets empty ones.
- An account key can never reach another account's data. Every new account endpoint needs a test for this.
- `domain` is plain Python: no database, network or system clock.
- `api`, `engine` and `history_loader` never import each other, `adapters` or `domain`. They use `services`, and take domain types from `services/types.py`.
- Read the time once per decision, through the `Clock` interface. Engine tests use a clock that moves on every reading.
- All times are UTC.
- API keys and `.env` never go into code, git, logs or the browser.

## Commands

See `backend/README.md`. All checks must pass before a change is finished.

## Working here

- Check a library's current docs before writing code that uses it.
- Database tests run against a real Postgres, not a mock.
- Change the schema only through an Alembic migration.
- Put backend docs in `backend/docs/`, and docs about the whole project in `docs/`.
- Draw diagrams in Mermaid, inside the Markdown files.
- Ask before adding a new service, a new data store or a new persistent dependency. Redis was considered and rejected.
- Write docs in plain, short English.
