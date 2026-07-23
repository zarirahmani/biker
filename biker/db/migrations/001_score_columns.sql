-- Adds quietness_score, beside_canal_score, through_park_score to `ways`.
--
-- Prerequisites (produced by the osm2pgrouting + ogr2ogr import -- see
-- README): `ways`, `ways_vertices_pgr`, `lines`, `multipolygons` must
-- already exist and be populated.
--
-- Run against the target database, e.g.:
--   psql -h localhost biker_gis -f 001_score_columns.sql

ALTER TABLE ways ADD COLUMN IF NOT EXISTS quietness_score double precision;
ALTER TABLE ways ADD COLUMN IF NOT EXISTS beside_canal_score double precision;
ALTER TABLE ways ADD COLUMN IF NOT EXISTS through_park_score double precision;

CREATE INDEX IF NOT EXISTS ways_geom_idx ON ways USING GIST (geom);
CREATE INDEX IF NOT EXISTS lines_geom_idx ON lines USING GIST (geom);
CREATE INDEX IF NOT EXISTS multipolygons_geom_idx ON multipolygons USING GIST (geom);
CREATE INDEX IF NOT EXISTS ways_osm_id_idx ON ways (osm_id);
CREATE INDEX IF NOT EXISTS lines_osm_id_idx ON lines (osm_id);

-- ---------------------------------------------------------------------
-- quietness_score: attribute join on road classification (`lines.highway`),
-- not proximity -- a shared lane on a quiet street still counts as quiet.
-- ---------------------------------------------------------------------
UPDATE ways AS w
SET quietness_score = CASE l.highway
    WHEN 'residential'   THEN 1.0
    WHEN 'living_street' THEN 1.0
    WHEN 'pedestrian'    THEN 1.0
    WHEN 'cycleway'      THEN 0.9
    WHEN 'path'          THEN 0.9
    WHEN 'track'         THEN 0.9
    WHEN 'unclassified'  THEN 0.7
    WHEN 'tertiary'      THEN 0.5
    WHEN 'secondary'     THEN 0.3
    WHEN 'primary'       THEN 0.1
    WHEN 'trunk'         THEN 0.0
    ELSE 0.5
END
FROM lines AS l
WHERE w.osm_id = l.osm_id::bigint;

-- ---------------------------------------------------------------------
-- beside_canal_score: spatial proximity to a waterway, via nearest-
-- neighbour (KNN `<->`) rather than a naive EXISTS/ST_DWithin scan --
-- the latter is far too slow across a million-row table.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS osm_waterways AS
SELECT osm_id AS id, name, waterway, geom
FROM lines
WHERE waterway IN ('river', 'canal');

CREATE INDEX IF NOT EXISTS osm_waterways_geom_idx ON osm_waterways USING GIST (geom);

UPDATE ways AS w
SET beside_canal_score = sub.score
FROM (
    SELECT w2.id,
        CASE
            WHEN nearest.dist_m <= 20 THEN 1.0
            WHEN nearest.dist_m <= 75 THEN 0.5
            ELSE 0.0
        END AS score
    FROM ways w2
    CROSS JOIN LATERAL (
        SELECT ST_Distance(w2.geom::geography, ww.geom::geography) AS dist_m
        FROM osm_waterways ww
        ORDER BY w2.geom <-> ww.geom
        LIMIT 1
    ) nearest
) sub
WHERE w.id = sub.id;

-- ---------------------------------------------------------------------
-- through_park_score: does the road's line actually cross a park polygon
-- (ST_Intersects), not just sit near one. Parks are pre-validated with
-- ST_MakeValid up front -- wrapping it inline in the join condition
-- blocks the planner from using the spatial index at all.
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS parks;
CREATE TABLE parks AS
SELECT ogc_fid, name, ST_MakeValid(geom) AS geom
FROM multipolygons
WHERE leisure = 'park';

CREATE INDEX parks_geom_idx ON parks USING GIST (geom);

UPDATE ways AS w
SET through_park_score = CASE
    WHEN EXISTS (
        SELECT 1 FROM parks p
        WHERE ST_Intersects(w.geom, p.geom)
    ) THEN 1.0
    ELSE 0.0
END;
