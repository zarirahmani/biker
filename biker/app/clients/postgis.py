import json
import os
import threading

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from . import tfl

# How close a road segment has to be to a reported closure to count as
# affected by it -- wide enough to cover snapping/geocoding noise between
# TfL's closure geometry and the OSM way, narrow enough not to swallow a
# parallel street.
CLOSURE_MATCH_BUFFER_M = 15
# The same buffer in degrees, for the index-friendly bbox prefilter before the
# exact metre check. 1 degree of longitude is only ~69km at London's latitude
# (vs ~111km for latitude), so size it for longitude -- over-wide is fine,
# the exact ST_DWithin check after it decides.
CLOSURE_BBOX_PAD_DEG = CLOSURE_MATCH_BUFFER_M / 60_000

# Multiplies (not replaces) a closed segment's cost, so pgr_dijkstra will
# still return a route through it if it's genuinely the only way through --
# same "inflate, don't forbid" approach as the preference weights below.
CLOSURE_COST_MULTIPLIER = 1000

# One routing query at a time: each loads ~250k edges into memory, and the DB
# shares a 1GB VM with this app. Concurrent requests wait here for their turn
# (the rest of each turn still runs in parallel).
_ROUTING_SLOT = threading.Semaphore(1)

# Separate from db.py's DATABASE_URL: the routing graph (ways, osm_waterways,
# parks) lives on the self-hosted Postgres+PostGIS+pgRouting VM, while the
# app's own data (route_history) stays on whatever DATABASE_URL points at
# (SQLite by default).
POSTGIS_DATABASE_URL = os.getenv("POSTGIS_DATABASE_URL")

_engine: Engine | None = None


def _get_engine() -> Engine:
    global _engine
    if _engine is None:
        if not POSTGIS_DATABASE_URL:
            raise RuntimeError(
                "POSTGIS_DATABASE_URL is not set. Point it at the self-hosted "
                "Postgres+PostGIS instance, e.g. "
                "postgresql+psycopg://user:pass@host/biker"
            )
        _engine = create_engine(POSTGIS_DATABASE_URL)
    return _engine


def _snap_to_vertex(conn, lat: float, lon: float) -> int | None:
    row = conn.execute(
        text(
            "SELECT id FROM ways_vertices_pgr "
            "ORDER BY geom <-> ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) LIMIT 1"
        ),
        {"lat": lat, "lon": lon},
    ).fetchone()
    return row.id if row else None


def _closed_segments_wkt(segments: list) -> str | None:
    """Build a MULTILINESTRING WKT literal from closure polylines for
    interpolation into edge_sql. Coordinates are cast to float before
    formatting, same guard as the weight clamps above -- this string gets
    baked directly into SQL text, not bound as a parameter."""
    lines = []
    for seg in segments:
        pts = ",".join(f"{float(lon)} {float(lat)}" for lon, lat in seg)
        if pts:
            lines.append(f"({pts})")
    return f"MULTILINESTRING({','.join(lines)})" if lines else None


def plan_scored_route(
    start: list,
    end: list,
    quietness_weight: float = 0.0,
    canal_weight: float = 0.0,
    park_weight: float = 0.0,
) -> dict:
    """Plan a cycling route over the self-hosted Greater London pgRouting
    graph, weighted by quietness / canal-proximity / park-crossing
    preferences (see db/migrations/001_score_columns.sql for what the
    scores mean). Only covers the imported OSM extract's area (Greater
    London) -- use `plan_route` (GraphHopper) outside that area.

    start/end are [lat, lon]. Weights are 0 (don't care) to 5 (strongly
    prefer); each segment's cost is length_m scaled up by how much it
    fails to match the requested preferences.
    """
    qw = max(0.0, min(float(quietness_weight), 5.0))
    cw = max(0.0, min(float(canal_weight), 5.0))
    pw = max(0.0, min(float(park_weight), 5.0))

    lat1, lon1 = start
    lat2, lon2 = end
    # Bound the graph pgr_dijkstra has to load to a box around start/end,
    # padded generously for detours -- an unbounded scan of the whole graph
    # is slow and, on a small instance, can exhaust available memory.
    pad = 0.05  # ~5km at London's latitude
    min_lon, max_lon = min(lon1, lon2) - pad, max(lon1, lon2) + pad
    min_lat, max_lat = min(lat1, lat2) - pad, max(lat1, lat2) + pad

    # Best-effort: a TfL outage shouldn't block routing, it just means we
    # route without closure-avoidance for this request.
    closed_wkt = _closed_segments_wkt(
        tfl.get_closed_segments(min_lon, min_lat, max_lon, max_lat)
    )

    with _ROUTING_SLOT, _get_engine().connect() as conn:
        source_id = _snap_to_vertex(conn, lat1, lon1)
        target_id = _snap_to_vertex(conn, lat2, lon2)
        if source_id is None or target_id is None:
            raise ValueError("Could not snap start/end to the routing graph.")

        # Find the closure-affected edges once, up front, via the ways.geom
        # spatial index (&& against each closure line's padded bbox), then
        # run the exact metre check only on those candidates. Checking every
        # edge in the box inside edge_sql instead meant ~250k edges x every
        # closure x cost+reverse_cost exact geography distances per request
        # -- ~200s on the small VM, past Cloudflare's 100s limit (HTTP 524).
        closed_ids: list[int] = []
        if closed_wkt:
            closed_ids = [
                row.id
                for row in conn.execute(
                    text(
                        "SELECT DISTINCT w.id FROM ways w JOIN ("
                        "  SELECT (ST_Dump(ST_GeomFromText(:wkt, 4326))).geom AS g"
                        ") c ON w.geom && ST_Expand(c.g, :pad_deg) "
                        "AND ST_DWithin(w.geom::geography, c.g::geography, :buf_m)"
                    ),
                    {
                        "wkt": closed_wkt,
                        "pad_deg": CLOSURE_BBOX_PAD_DEG,
                        "buf_m": CLOSURE_MATCH_BUFFER_M,
                    },
                )
            ]
        # Joined in (hash join, one pass) rather than `id = ANY(array)`, which
        # scans the whole ~1-2k id array for each of the ~250k edges.
        closure_join = (
            f" LEFT JOIN (SELECT unnest('{{{','.join(str(int(i)) for i in closed_ids)}}}'::bigint[]) AS closed_id) cl"
            f" ON cl.closed_id = ways.id"
            if closed_ids else ""
        )
        closure_penalty = (
            f" * CASE WHEN cl.closed_id IS NOT NULL THEN {CLOSURE_COST_MULTIPLIER} ELSE 1 END"
            if closed_ids else ""
        )

        # qw/cw/pw are validated floats (clamped above) -- interpolated directly
        # since pgr_dijkstra's inner edge query can't be parameterised the
        # normal way. Everything else (coordinates, ids) stays properly bound.
        # closed_ids are integers straight from our own ways table, cast with
        # int() above, so they're likewise safe to interpolate.
        edge_sql = (
            f"SELECT ways.id, source, target, "
            f"(length_m * (1 + {qw}*(1-COALESCE(quietness_score,0.5)) "
            f"               + {cw}*(1-beside_canal_score) "
            f"               + {pw}*(1-through_park_score))){closure_penalty} AS cost, "
            f"(length_m * (1 + {qw}*(1-COALESCE(quietness_score,0.5)) "
            f"               + {cw}*(1-beside_canal_score) "
            f"               + {pw}*(1-through_park_score))){closure_penalty} AS reverse_cost "
            f"FROM ways{closure_join} "
            f"WHERE ways.geom && ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat}, 4326)"
        )

        rows = conn.execute(
            text(
                """
                SELECT r.node, w.source, w.target, w.length_m,
                       w.quietness_score, w.beside_canal_score, w.through_park_score,
                       ST_AsGeoJSON(w.geom) AS geom_json
                FROM pgr_dijkstra(:edge_sql, :source_id, :target_id, directed := true) r
                JOIN ways w ON w.id = r.edge
                ORDER BY r.seq
                """
            ),
            {"edge_sql": edge_sql, "source_id": source_id, "target_id": target_id},
        ).fetchall()

    if not rows:
        raise ValueError("pgr_dijkstra found no path between these two points.")

    polyline: list[list[float]] = []
    total_m = quiet_m = canal_m = park_m = 0.0
    for row in rows:
        coords = json.loads(row.geom_json)["coordinates"]  # [[lon, lat], ...]
        if row.node == row.target:  # edge traversed backward relative to its stored geometry
            coords = list(reversed(coords))
        points = [[c[1], c[0]] for c in coords]  # -> [lat, lon]
        if polyline and polyline[-1] == points[0]:
            points = points[1:]  # shared joint with the previous segment
        polyline.extend(points)

        total_m += row.length_m
        if (row.quietness_score or 0) >= 0.7:
            quiet_m += row.length_m
        if (row.beside_canal_score or 0) >= 0.5:
            canal_m += row.length_m
        if row.through_park_score == 1:
            park_m += row.length_m

    AVG_SPEED_KMH = 15.0  # no real speed model on this graph -- rough cycling-pace estimate

    return {
        "distance_km": round(total_m / 1000, 2),
        "time_min": round((total_m / 1000) / AVG_SPEED_KMH * 60, 1),
        "route": polyline,
        "pct_quiet": round(100 * quiet_m / total_m, 1) if total_m else 0,
        "pct_beside_canal": round(100 * canal_m / total_m, 1) if total_m else 0,
        "pct_through_park": round(100 * park_m / total_m, 1) if total_m else 0,
    }
