#!/usr/bin/env bash
# Dumps the local PostGIS/pgRouting database to biker/db/backups/ (gitignored --
# these are large binary files, not something to commit). This is the whole
# routing graph plus the quietness_score/beside_canal_score/through_park_score
# columns baked in, so restoring this one file skips re-running the OSM
# import and the scoring migration entirely.
#
# Usage: ./backup.sh [database_name]

set -euo pipefail

DB_NAME="${1:-biker_gis}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="$HERE/backups"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT_FILE="$BACKUP_DIR/${DB_NAME}_${STAMP}.dump"

export PATH="/opt/homebrew/opt/postgresql@18/bin:$PATH"

mkdir -p "$BACKUP_DIR"

echo "==> Dumping $DB_NAME to $OUT_FILE"
pg_dump -h localhost -d "$DB_NAME" --no-owner --no-privileges -Fc -f "$OUT_FILE"

echo "==> Done: $(du -h "$OUT_FILE" | cut -f1)"
echo "Restore with: ./restore.sh $OUT_FILE [database_name]"
