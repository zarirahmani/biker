# %% ------------------------------------------------------------------
# Route Scoring Agent -- natural language in, personalised route (+ the weights) out
# ------------------------------------------------------------------
# Schema/context + question -> model writes
# structured params -> guardrail -> execute -> rows? explain the route
#                                            -> error? feed it back and retry (max 3 tries)
#
# The database (ways / ways_vertices_pgr, scored with quietness_score,
# beside_canal_score, through_park_score) has no idea what "quiet route
# beside a canal" means -- it only understands numbers plugged into the cost
# formula. This agent's whole job is translation:
#   intent -> weights   (generate_weights)
#   weights -> path      (run_weighted_route, pure SQL/pgRouting, no LLM)
#   path -> explanation  (explain_route)
# It never touches the routing computation itself.
#
# Walk it: "Run Cell" on each `# %%` (run Setup first). The early cells need
# no API key -- they just talk to Postgres.

# %% ------------------------------------------------------------------
# Setup
# ------------------------------------------------------------------
import json
import os
import re
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
APP_ROOT = HERE.parents[0]          # biker/app
sys.path.insert(0, str(APP_ROOT))   # -> `from agent.prompts import ...` style imports

load_dotenv(HERE.parents[2] / ".env")  # biker/app/agent -> app -> biker -> repo root

from langchain.chat_models import init_chat_model  # noqa: E402

DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "openrouter:qwen/qwen3-vl-32b-instruct")
_model = init_chat_model(DEFAULT_MODEL)


def chat(messages: list[dict], system: str | None = None) -> str:
    """Thin wrapper so this file reads like the SQL agent's `chat()` calls."""
    lc_messages = ([("system", system)] if system else []) + [
        (m["role"], m["content"]) for m in messages
    ]
    return _model.invoke(lc_messages).content


POSTGIS_DATABASE_URL = os.getenv("POSTGIS_DATABASE_URL", "")
if not POSTGIS_DATABASE_URL:
    print("⚠  POSTGIS_DATABASE_URL not set -- see biker/app/clients/postgis.py")


def _connect() -> psycopg.Connection:
    # psycopg.connect() wants a plain "postgresql://" DSN, not SQLAlchemy's
    # "postgresql+psycopg://" dialect prefix.
    dsn = POSTGIS_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return psycopg.connect(dsn)


# %% ------------------------------------------------------------------
# get_score_context: tell the model what the score columns mean  (no API)
# ------------------------------------------------------------------
def get_score_context() -> str:
    """Describe the routing graph's scored columns -- the model's whole
    picture of what levers it has, same role get_schema() plays for SQL."""
    return (
        "Table `ways` is the routable road graph (one row per road segment). "
        "Relevant columns:\n"
        "- length_m: physical length of the segment, in metres.\n"
        "- quietness_score (0-1): 1 = quiet residential/traffic-free, 0 = busy main road.\n"
        "- beside_canal_score (0-1): 1 = directly beside a canal/river, 0.5 = nearby, 0 = far.\n"
        "- through_park_score (0 or 1): 1 = the segment runs through a park, 0 = it doesn't.\n"
        "Routing cost per segment is computed as:\n"
        "  length_m * (1 + quietness_weight*(1-quietness_score)\n"
        "                + canal_weight*(1-beside_canal_score)\n"
        "                + park_weight*(1-through_park_score))\n"
        "Higher weight = that aspect matters more to this rider; weight 0 = rider doesn't care."
    )


print(get_score_context())


# %% ------------------------------------------------------------------
# validate_weights: the safety guardrail  (no API)
# ------------------------------------------------------------------
ALLOWED_KEYS = {"quietness_weight", "canal_weight", "park_weight"}
MAX_WEIGHT = 5.0


def validate_weights(weights: dict) -> dict | str:
    """Only the three known keys, only numbers, clamped to [0, MAX_WEIGHT].
    Returns a clean dict, or an error string to feed back for a retry.
    These values get interpolated into a SQL string (pgr_dijkstra's inner
    edge query can't be parameterised the normal way), so anything not a
    plain validated number never reaches the query."""
    if not isinstance(weights, dict):
        return f"Expected a JSON object, got: {weights!r}"
    extra = set(weights) - ALLOWED_KEYS
    if extra:
        return f"Unknown keys: {extra}. Only {ALLOWED_KEYS} are allowed."
    clean = {}
    for key in ALLOWED_KEYS:
        value = weights.get(key, 0)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return f"{key} must be a number, got: {value!r}"
        clean[key] = max(0.0, min(float(value), MAX_WEIGHT))
    return clean


print(validate_weights({"quietness_weight": 2.5, "canal_weight": 0.3, "park_weight": 0}))
print(validate_weights({"quietness_weight": "high"}))


# %% ------------------------------------------------------------------
# generate_weights: ask the model to translate intent -> numbers  (uses the API)
# ------------------------------------------------------------------
def _strip_fences(text: str) -> str:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return (fenced.group(1) if fenced else text).strip()


def generate_weights(request: str, context: str, last_error: str | None = None) -> dict | str:
    system = (
        "You translate a cyclist's free-text request into routing weights for "
        "the Loom & Co.-style Postgres/pgRouting graph described below. Return "
        "ONE JSON object with exactly the keys quietness_weight, canal_weight, "
        "park_weight, each a number from 0 (don't care) to 5 (strongly prefer). "
        "No prose, no code fences, nothing else."
    )
    user = f"{context}\n\nRider's request: {request}"
    if last_error:
        user += f"\n\nYour previous output was invalid: {last_error}\nFix it."
    raw = _strip_fences(chat([{"role": "user", "content": user}], system=system))
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        return f"Could not parse JSON: {e}. Raw output: {raw}"


# %% ------------------------------------------------------------------
# run_weighted_route: snap coords -> vertices -> pgr_dijkstra  (no API)
# ------------------------------------------------------------------
def run_weighted_route(
    start: tuple[float, float], end: tuple[float, float], weights: dict
) -> tuple[list[tuple], list[str]] | str:
    """start/end are (lat, lon). Returns (rows, cols) of the path's edges, or
    an error string. Weights are already-validated floats (see
    validate_weights) -- only they get interpolated into the SQL text; start,
    end, and everything else stay as normal bound parameters."""
    qw, cw, pw = weights["quietness_weight"], weights["canal_weight"], weights["park_weight"]

    # Bound the graph pgr_dijkstra has to load to a box around start/end,
    # padded generously for detours. Without this, the inner query computes
    # the weighted cost for all ~1.15M rows of `ways` on every request --
    # slow, and on a small instance (e.g. a 1GB-RAM VM) can exhaust memory
    # and get the whole Postgres process OOM-killed.
    lat1, lon1 = start
    lat2, lon2 = end
    pad = 0.05  # ~5km at London's latitude -- generous room for a detour
    min_lon, max_lon = min(lon1, lon2) - pad, max(lon1, lon2) + pad
    min_lat, max_lat = min(lat1, lat2) - pad, max(lat1, lat2) + pad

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
    try:
        with _connect() as con, con.cursor() as cur:
            cur.execute(
                "SELECT id FROM ways_vertices_pgr "
                "ORDER BY geom <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326) LIMIT 1",
                (start[1], start[0]),
            )
            source_id = cur.fetchone()
            cur.execute(
                "SELECT id FROM ways_vertices_pgr "
                "ORDER BY geom <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326) LIMIT 1",
                (end[1], end[0]),
            )
            target_id = cur.fetchone()
            if not source_id or not target_id:
                return "Could not snap start/end to the routing graph (no nearby vertex found)."

            cur.execute(
                """
                SELECT r.seq, r.agg_cost, w.name, w.length_m,
                       w.quietness_score, w.beside_canal_score, w.through_park_score
                FROM pgr_dijkstra(%s, %s, %s, directed := true) r
                JOIN ways w ON w.id = r.edge
                ORDER BY r.seq
                """,
                (edge_sql, source_id[0], target_id[0]),
            )
            rows = cur.fetchall()
            cols = [d.name for d in cur.description]
            if not rows:
                return "pgr_dijkstra returned no path between these two points."
            return rows, cols
    except Exception as e:  # noqa: BLE001
        return f"SQLError: {e}"


# %% ------------------------------------------------------------------
# explain_route: read the scores back out, in reverse  (uses the API)
# ------------------------------------------------------------------
def _route_stats(rows: list[tuple], cols: list[str]) -> dict:
    i = {c: idx for idx, c in enumerate(cols)}
    total_m = sum(r[i["length_m"]] for r in rows)
    quiet_m = sum(r[i["length_m"]] for r in rows if (r[i["quietness_score"]] or 0) >= 0.7)
    canal_m = sum(r[i["length_m"]] for r in rows if (r[i["beside_canal_score"]] or 0) >= 0.5)
    park_m = sum(r[i["length_m"]] for r in rows if r[i["through_park_score"]] == 1)
    return {
        "distance_km": round(total_m / 1000, 2),
        "pct_quiet": round(100 * quiet_m / total_m, 1) if total_m else 0,
        "pct_beside_canal": round(100 * canal_m / total_m, 1) if total_m else 0,
        "pct_through_park": round(100 * park_m / total_m, 1) if total_m else 0,
    }


def explain_route(request: str, weights: dict, rows: list[tuple], cols: list[str]) -> str:
    stats = _route_stats(rows, cols)
    system = (
        "Explain this cycling route in one or two sentences, referencing only "
        "the stats given -- e.g. distance and what fraction is quiet/beside a "
        "canal/through a park, tying it back to what the rider asked for."
    )
    user = f"Rider's request: {request}\nRoute stats: {stats}"
    summary = chat([{"role": "user", "content": user}], system=system)
    return f"{summary}\n\nWeights used: {weights}\nStats: {stats}"


# %% ------------------------------------------------------------------
# answer: generate -> guard -> execute -> self-correct -> explain
# ------------------------------------------------------------------
def answer(
    request: str, start: tuple[float, float], end: tuple[float, float], max_tries: int = 3
) -> str:
    context = get_score_context()
    error: str | None = None
    for _ in range(max_tries):
        weights = generate_weights(request, context, error)
        if isinstance(weights, str):  # bad JSON -> retry with feedback
            error = weights
            continue
        clean = validate_weights(weights)
        if isinstance(clean, str):  # bad values -> retry with feedback
            error = clean
            continue
        result = run_weighted_route(start, end, clean)
        if isinstance(result, str):  # SQL/snap error -> retry with feedback
            error = result
            continue
        rows, cols = result
        return explain_route(request, clean, rows, cols)
    return f"Failed after {max_tries} tries. Last error: {error}"


# %% ------------------------------------------------------------------
# Run it  (uses the API)
# ------------------------------------------------------------------
if __name__ == "__main__":
    # King's Cross -> Camden Lock, an area with both busy roads and canal path options.
    START = (51.5320, -0.1233)
    END = (51.5390, -0.1465)
    requests = [
        "I want a quiet ride, don't really care about parks, avoid main roads.",
        "Fastest way there, I don't mind busy roads.",
        "I'd love to ride beside the canal and through any parks on the way.",
    ]
    for r in requests:
        print(f"\nRequest: {r}\n{answer(r, START, END)}")
