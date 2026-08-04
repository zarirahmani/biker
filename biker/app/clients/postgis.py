import json
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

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


def _resolve_map_feature(conn, query: str, feature_type: str | None = None) -> dict:
    """Resolve a user-named map feature to OSM rows in the local import.

    The route query later interpolates only numeric ids and a fixed table
    choice; user text is used here with bound parameters.
    """
    q = query.strip()
    if not q:
        raise ValueError("Feature name is empty.")

    normalized_type = (feature_type or "").strip().lower() or None
    core_q = q
    for prefix in ("the river ", "river ", "the canal ", "canal "):
        if core_q.lower().startswith(prefix):
            core_q = core_q[len(prefix) :].strip()
            break
    params = {"exact": q, "query": f"%{q}%", "core_query": f"%{core_q}%"}

    line_filters = ["(name ILIKE :query OR name ILIKE :core_query)"]
    if normalized_type == "waterway":
        line_filters.append("waterway IS NOT NULL")
    elif normalized_type == "trail":
        line_filters.append("highway IN ('cycleway', 'path', 'track', 'footway')")
    elif normalized_type == "park":
        line_filters.append("FALSE")

    line_sql = text(
        f"""
        SELECT 'lines' AS source_table, osm_id::bigint AS feature_id, name,
               waterway, NULL::text AS leisure, ST_Length(geom::geography) AS length_m
        FROM lines
        WHERE {' AND '.join(line_filters)}
          AND osm_id IS NOT NULL
        ORDER BY
          CASE WHEN lower(name) = lower(:exact) THEN 0 ELSE 1 END,
          ST_Length(geom::geography) DESC
        LIMIT 25
        """
    )
    line_rows = conn.execute(line_sql, params).fetchall()
    if line_rows:
        first = line_rows[0]
        matching_name = first.name
        ids = [
            row.feature_id
            for row in line_rows
            if row.name == matching_name or str(row.name).lower() == q.lower()
        ]
        return {
            "source_table": "lines",
            "ids": ids,
            "name": matching_name,
            "feature_type": first.waterway or normalized_type or "line",
        }

    if normalized_type in (None, "park"):
        park_rows = conn.execute(
            text(
                """
                SELECT 'multipolygons' AS source_table, ogc_fid AS feature_id,
                       name, NULL::text AS waterway, leisure,
                       ST_Area(geom::geography) AS area_m2
                FROM multipolygons
                WHERE (name ILIKE :query OR name ILIKE :core_query)
                  AND leisure = 'park'
                ORDER BY
                  CASE WHEN lower(name) = lower(:exact) THEN 0 ELSE 1 END,
                  ST_Area(geom::geography) DESC
                LIMIT 25
                """
            ),
            params,
        ).fetchall()
        if park_rows:
            first = park_rows[0]
            matching_name = first.name
            ids = [
                row.feature_id
                for row in park_rows
                if row.name == matching_name or str(row.name).lower() == q.lower()
            ]
            return {
                "source_table": "multipolygons",
                "ids": ids,
                "name": matching_name,
                "feature_type": "park",
            }

    raise ValueError(f"Could not find a map feature named {query!r}.")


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

    # qw/cw/pw are validated floats (clamped above) -- interpolated directly
    # since pgr_dijkstra's inner edge query can't be parameterised the
    # normal way. Everything else (coordinates, ids) stays properly bound.
    edge_sql = (
        f"SELECT id, source, target, "
        f"length_m * (1 + {qw}*(1-COALESCE(quietness_score,0.5)) "
        f"               + {cw}*(1-beside_canal_score) "
        f"               + {pw}*(1-through_park_score)) AS cost, "
        f"length_m * (1 + {qw}*(1-COALESCE(quietness_score,0.5)) "
        f"               + {cw}*(1-beside_canal_score) "
        f"               + {pw}*(1-through_park_score)) AS reverse_cost "
        f"FROM ways "
        f"WHERE geom && ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat}, 4326)"
    )

    with _get_engine().connect() as conn:
        source_id = _snap_to_vertex(conn, lat1, lon1)
        target_id = _snap_to_vertex(conn, lat2, lon2)
        if source_id is None or target_id is None:
            raise ValueError("Could not snap start/end to the routing graph.")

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


def plan_feature_route(
    start: list,
    end: list,
    feature_name: str,
    feature_type: str | None = None,
    feature_weight: float = 5.0,
    quietness_weight: float = 0.0,
    park_weight: float = 0.0,
) -> dict:
    """Plan a route that prefers staying near a named OSM feature.

    This handles requests like "along the River Thames" or "near Regent's
    Canal" without baking city-specific feature names into the schema.
    """
    fw = max(0.0, min(float(feature_weight), 5.0))
    qw = max(0.0, min(float(quietness_weight), 5.0))
    pw = max(0.0, min(float(park_weight), 5.0))

    with _get_engine().connect() as conn:
        lat1, lon1 = start
        lat2, lon2 = end
        feature = _resolve_map_feature(conn, feature_name, feature_type)
        ids = ",".join(str(int(i)) for i in feature["ids"])
        if feature["source_table"] == "lines":
            feature_cte = (
                f"SELECT ST_UnaryUnion(ST_Collect(geom)) AS geom "
                f"FROM lines WHERE osm_id::bigint IN ({ids})"
            )
        else:
            feature_cte = (
                f"SELECT ST_UnaryUnion(ST_Collect(geom)) AS geom "
                f"FROM multipolygons WHERE ogc_fid IN ({ids})"
            )

        source_id = _snap_to_vertex(conn, lat1, lon1)
        target_id = _snap_to_vertex(conn, lat2, lon2)
        if source_id is None or target_id is None:
            raise ValueError("Could not snap start/end to the routing graph.")

        rows = []
        last_error: Exception | None = None
        conn.execute(text("SET statement_timeout = '20000ms'"))
        for pad in (0.08, 0.15):
            min_lon, max_lon = min(lon1, lon2) - pad, max(lon1, lon2) + pad
            min_lat, max_lat = min(lat1, lat2) - pad, max(lat1, lat2) + pad
            edge_sql = (
                f"WITH feature AS ({feature_cte}), scored_edges AS ("
                f"SELECT w.id, w.source, w.target, w.length_m, "
                f"CASE "
                f"  WHEN ST_DWithin(w.geom, feature.geom, 0.0003) THEN 1.0 "
                f"  WHEN ST_DWithin(w.geom, feature.geom, 0.001) THEN 0.5 "
                f"  ELSE 0.0 "
                f"END AS beside_feature_score, "
                f"COALESCE(w.quietness_score, 0.5) AS quietness_score, "
                f"COALESCE(w.through_park_score, 0) AS through_park_score "
                f"FROM ways w CROSS JOIN feature "
                f"WHERE w.geom && ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat}, 4326)"
                f") "
                f"SELECT id, source, target, "
                f"length_m * (1 + {fw}*(1-beside_feature_score) "
                f"               + {qw}*(1-quietness_score) "
                f"               + {pw}*(1-through_park_score)) AS cost, "
                f"length_m * (1 + {fw}*(1-beside_feature_score) "
                f"               + {qw}*(1-quietness_score) "
                f"               + {pw}*(1-through_park_score)) AS reverse_cost "
                f"FROM scored_edges"
            )
            try:
                rows = conn.execute(
                    text(
                        f"""
                        WITH feature AS ({feature_cte})
                        SELECT r.node, w.source, w.target, w.length_m,
                               w.quietness_score, w.through_park_score,
                               CASE
                                 WHEN ST_DWithin(w.geom, feature.geom, 0.0003) THEN 1.0
                                 WHEN ST_DWithin(w.geom, feature.geom, 0.001) THEN 0.5
                                 ELSE 0.0
                               END AS beside_feature_score,
                               ST_AsGeoJSON(w.geom) AS geom_json
                        FROM pgr_dijkstra(:edge_sql, :source_id, :target_id, directed := false) r
                        JOIN ways w ON w.id = r.edge
                        CROSS JOIN feature
                        ORDER BY r.seq
                        """
                    ),
                    {"edge_sql": edge_sql, "source_id": source_id, "target_id": target_id},
                ).fetchall()
            except DBAPIError as exc:
                last_error = exc
                conn.rollback()
                conn.execute(text("SET statement_timeout = '20000ms'"))
            if rows:
                break

    if not rows:
        if last_error:
            raise ValueError("Timed out while planning a named-feature route.") from last_error
        raise ValueError("pgr_dijkstra found no path between these two points.")

    polyline: list[list[float]] = []
    total_m = quiet_m = feature_m = park_m = 0.0
    for row in rows:
        coords = json.loads(row.geom_json)["coordinates"]
        if row.node == row.target:
            coords = list(reversed(coords))
        points = [[c[1], c[0]] for c in coords]
        if polyline and polyline[-1] == points[0]:
            points = points[1:]
        polyline.extend(points)

        total_m += row.length_m
        if (row.quietness_score or 0) >= 0.7:
            quiet_m += row.length_m
        if (row.beside_feature_score or 0) >= 0.5:
            feature_m += row.length_m
        if row.through_park_score == 1:
            park_m += row.length_m

    AVG_SPEED_KMH = 15.0

    return {
        "distance_km": round(total_m / 1000, 2),
        "time_min": round((total_m / 1000) / AVG_SPEED_KMH * 60, 1),
        "route": polyline,
        "feature_name": feature["name"],
        "feature_type": feature["feature_type"],
        "pct_near_feature": round(100 * feature_m / total_m, 1) if total_m else 0,
        "pct_quiet": round(100 * quiet_m / total_m, 1) if total_m else 0,
        "pct_through_park": round(100 * park_m / total_m, 1) if total_m else 0,
    }
