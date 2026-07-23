#!/usr/bin/env bash
# One-time setup for a local Postgres+PostGIS+pgRouting database -- what
# `db/import_osm.sh` and the app's POSTGIS_DATABASE_URL need to run locally.
#
# Idempotent: safe to re-run.
#
# Usage: ./setup_local_postgres.sh [database_name]

set -euo pipefail

DB_NAME="${1:-biker_gis}"

# Must match whatever Postgres version the `postgis` formula was actually
# built against on this machine -- check with `brew info postgis` if this
# script fails with "extension postgis is not available". On this project
# postgis was built for postgresql@17/@18, NOT @16, despite @16 being a
# valid-looking default -- mismatches here fail at CREATE EXTENSION time,
# not at install time, which makes it a confusing failure if you guess wrong.
PG_FORMULA="postgresql@18"
DATA_DIR="/opt/homebrew/var/${PG_FORMULA}"

echo "==> Installing $PG_FORMULA, postgis, and OSM import tools (skips if already installed)"
brew list "$PG_FORMULA" &>/dev/null || brew install "$PG_FORMULA"
brew list postgis &>/dev/null || brew install postgis
brew list osmium-tool &>/dev/null || brew install osmium-tool
brew list osm2pgrouting &>/dev/null || brew install osm2pgrouting
brew list gdal &>/dev/null || brew install gdal

export PATH="/opt/homebrew/opt/${PG_FORMULA}/bin:$PATH"

if [ ! -d "$DATA_DIR" ]; then
  echo "==> Initializing data directory at $DATA_DIR"
  initdb --locale=C -E UTF-8 "$DATA_DIR"
else
  echo "==> Data directory already exists at $DATA_DIR, skipping initdb"
fi

echo "==> Starting $PG_FORMULA"
brew services start "$PG_FORMULA"
sleep 3

echo "==> Creating database '$DB_NAME' (skips if it already exists)"
createdb -h localhost "$DB_NAME" 2>/dev/null || echo "    (already exists)"

echo "==> Enabling extensions"
psql -h localhost "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS postgis;"
psql -h localhost "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS pgrouting;"
psql -h localhost "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS hstore;"

echo ""
echo "==> Done. Set in your .env:"
echo "    POSTGIS_DATABASE_URL=\"postgresql+psycopg://$(whoami)@localhost/$DB_NAME\""
echo ""
echo "Next: db/import_osm.sh to load an OSM extract, then db/migrations/001_score_columns.sql."
