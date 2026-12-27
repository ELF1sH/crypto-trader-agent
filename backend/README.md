# Backend

A simulated BTC futures exchange: real market data from Binance, fake money. How it works is described in [docs](docs/architecture.md).

## Run it

You need Docker. From the root of the repository:

1. Copy `.env.example` to `.env` and fill in the three secrets.
2. Start everything. Migrations run by themselves:

   ```bash
   docker compose up -d --build --wait
   ```

3. Load all available history, once. It can be run again safely, and then adds only what is missing:

   ```bash
   docker compose run --rm history-loader
   ```

Swagger is at <http://localhost:8000/docs>. Use the `ADMIN_API_KEY` from `.env` to create an account and its first API key.

| To | Run |
|---|---|
| Follow the logs | `docker compose logs -f engine api` |
| Stop, and keep the data | `docker compose down` |

`docker compose down -v` deletes the database with all accounts and history.

## Work on it

You need [uv](https://docs.astral.sh/uv/). From `backend/`:

```bash
uv sync
```

```bash
docker compose -f compose.test.yaml up -d --wait
```

The tests use this second Postgres. It keeps nothing on disk and never touches the real database.

| Check | Command |
|---|---|
| Format | `uv run ruff format` |
| Lint | `uv run ruff check --fix` |
| Types | `uv run mypy` |
| Import rules | `uv run lint-imports` |
| Tests | `uv run pytest` |

The same checks run on GitHub for every push.

### Change the schema

1. Edit `src/exchange/adapters/db/models.py`.
2. Create a migration, using the owner of a database that is up to date:

   ```bash
   MIGRATION_DATABASE_URL=postgresql+asyncpg://... uv run alembic revision --autogenerate -m "what changes"
   ```

3. Read the new file in `migrations/versions/`. Give `exchange_app` its rights on new tables.
