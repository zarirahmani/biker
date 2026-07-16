import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

# Separate from db.py's DATABASE_URL: the routing graph (cycling_edges,
# osm_waterways) lives in Postgres/PostGIS, while the app's own data
# (route_history) stays on whatever DATABASE_URL points at (SQLite by
# default). Point this at your self-hosted PostGIS instance once it exists.
POSTGIS_DATABASE_URL = os.getenv("POSTGIS_DATABASE_URL")

_engine: Engine | None = None


def _get_engine() -> Engine:
    global _engine
    if _engine is None:
        if not POSTGIS_DATABASE_URL:
            raise RuntimeError(
                "POSTGIS_DATABASE_URL is not set. Point it at a Postgres database "
                "with the PostGIS extension enabled, e.g. "
                "postgresql+psycopg://user:pass@localhost/biker_gis"
            )
        _engine = create_engine(POSTGIS_DATABASE_URL)
    return _engine


def find_nearby_canals(lat: float, lon: float, radius_m: float = 100) -> list[dict]:
    """Find canals/rivers within radius_m metres of a point.

    Queries the `osm_waterways` table (id, name, waterway, geom columns;
    geom as geometry(LineString/MultiLineString, 4326)) with ST_DWithin on
    the geography cast, so radius_m is in metres regardless of latitude.
    """
    query = text(
        """
        SELECT
            id,
            name,
            waterway,
            ST_Distance(
                geom::geography,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography
            ) AS distance_m
        FROM osm_waterways
        WHERE waterway IN ('canal', 'river')
          AND ST_DWithin(
                geom::geography,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                :radius_m
              )
        ORDER BY distance_m
        """
    )

    with _get_engine().connect() as conn:
        rows = conn.execute(query, {"lat": lat, "lon": lon, "radius_m": radius_m})
        return [
            {
                "id": row.id,
                "name": row.name,
                "waterway": row.waterway,
                "distance_m": round(row.distance_m, 1),
            }
            for row in rows
        ]
