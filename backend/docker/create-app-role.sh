#!/bin/sh
# Runs once, when the database is created. The application's user gets a password here, and its
# limited rights in the first migration.
set -eu
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    --set ON_ERROR_STOP=1 --set password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE exchange_app LOGIN PASSWORD :'password';
SQL
