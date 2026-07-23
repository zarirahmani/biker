#!/usr/bin/env bash
# Imports an OSM extract (.osm.pbf) into a Postgres+PostGIS+pgRouting database.
#
# Produces:
#   - ways, ways_vertices_pgr, pointsofinterest, configuration
#     (osm2pgrouting: the routable road graph)
#   - lines, points, multipolygons, multilinestrings, other_relations
#     (ogr2ogr: raw tagged features -- highway/cycleway/waterway/leisure tags
#     etc., used later by migrations/001_score_columns.sql)
#
# Requires: osmium-tool, osm2pgrouting, gdal (ogr2ogr)
#   brew install osmium-tool osm2pgrouting gdal
# Requires: PGHOST, PGDATABASE, PGUSER, PGPASSWORD set in the environment
#   (or a matching ~/.pgpass entry).
#
# Usage: ./import_osm.sh path/to/extract.osm.pbf

set -euo pipefail

PBF_FILE="${1:?Usage: $0 path/to/extract.osm.pbf}"
OSM_FILE="${PBF_FILE%.pbf}"  # osm2pgrouting needs XML, not .pbf -- see conversion step below
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

: "${PGHOST:?Set PGHOST}"
: "${PGDATABASE:?Set PGDATABASE}"
: "${PGUSER:?Set PGUSER}"
: "${PGPASSWORD:?Set PGPASSWORD}"
PGPORT="${PGPORT:-5432}"

echo "==> Converting $PBF_FILE to OSM XML (osm2pgrouting can't read .pbf directly)"
osmium cat "$PBF_FILE" -o "$OSM_FILE" --overwrite

echo "==> Building the routable road graph (ways, ways_vertices_pgr) via osm2pgrouting"
osm2pgrouting \
  --file "$OSM_FILE" \
  --conf "$HERE/mapconfig.xml" \
  --dbname "$PGDATABASE" \
  --username "$PGUSER" \
  --host "$PGHOST" \
  --port "$PGPORT" \
  -W "$PGPASSWORD" \
  --clean

echo "==> Importing raw tagged features (lines, points, multipolygons, ...) via ogr2ogr"
ogr2ogr -f "PostgreSQL" \
  "PG:host=$PGHOST port=$PGPORT dbname=$PGDATABASE user=$PGUSER password=$PGPASSWORD" \
  "$PBF_FILE" \
  -progress \
  -overwrite \
  -lco GEOMETRY_NAME=geom \
  -nlt PROMOTE_TO_MULTI

echo "==> Done. Next, populate the score columns:"
echo "    psql -h $PGHOST -d $PGDATABASE -f $HERE/migrations/001_score_columns.sql"
