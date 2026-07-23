#!/usr/bin/env bash
# Restores a dump produced by backup.sh into a (new or existing) local
# database.
#
# Usage: ./restore.sh path/to/dump_file.dump [database_name]

set -euo pipefail

DUMP_FILE="${1:?Usage: $0 path/to/dump_file.dump [database_name]}"
DB_NAME="${2:-biker_gis}"

export PATH="/opt/homebrew/opt/postgresql@18/bin:$PATH"

echo "==> Ensuring extensions are enabled on '$DB_NAME'"
createdb -h localhost "$DB_NAME" 2>/dev/null || echo "    (database already exists)"
psql -h localhost "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS postgis;"
psql -h localhost "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS pgrouting;"
psql -h localhost "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS hstore;"

echo "==> Restoring $DUMP_FILE into $DB_NAME"
pg_restore -h localhost --dbname="$DB_NAME" --no-owner --no-privileges -j 4 "$DUMP_FILE"

echo "==> Done. Verifying:"
psql -h localhost "$DB_NAME" -c "SELECT count(*) AS ways_rows FROM ways;"
