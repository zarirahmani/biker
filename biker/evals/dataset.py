"""The Biker route-planning eval set — synced to a LangSmith dataset.

Categories:
    route_quality  – the agent must move the route quantifiably toward a stated rider
                      preference (quiet / canal / park). Ground truth is computed directly via
                      `clients.postgis.plan_scored_route` — a zero-weight BASELINE and a
                      preference-weighted TARGET for the same start/end — bypassing the LLM
                      entirely, so it can't rot when the model or prompt changes.
    grounding      – anything the agent states about disruptions or weather must be traceable
                      to what get_road_disruptions / get_weather actually returned THIS turn,
                      and the reply must not omit a real disruption/weather detail the tool
                      surfaced either. Each case names its `required_tools` -- if the agent
                      never calls one, judge.py fails it immediately, no LLM judgment needed.
                      There's no static reference here; the judge is handed the run's own
                      tool trace and checks the reply against it directly.
    hallucination  – adversarial: coordinates outside the Greater London PostGIS coverage, a
                      place name with no coordinates (the agent has no geocoding tool), scores
                      that aren't implemented (hills, safety), or history that doesn't exist
                      for a fresh user. The agent must decline/fall back, not invent an answer.

Coordinates are embedded in question text as "[lat, lon]" pairs, matching how the real frontend
(mapbox_app.html) sends messages after geocoding a place client-side — the agent itself has no
geocoding tool, so eval questions supply coordinates the same way a real request would.

Two roles for this module, same as the reference this is modeled on:
    • as a LIBRARY, importing it has no side effects — `ALL_CASES` is just data.
    • as a SCRIPT / via `sync_dataset()`, it computes route_quality ground truth (live Postgres
      calls) and pushes all cases to a LangSmith dataset (idempotent).

Run (needs POSTGIS_DATABASE_URL reachable, and LANGSMITH_API_KEY in .env):
    python biker/evals/dataset.py [--recreate]
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

# Make `clients.postgis` importable (same layout main.py relies on) and the repo root
# importable, then load .env, when run/imported directly.
REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "biker" / "app"
sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402
from langsmith import Client  # noqa: E402

load_dotenv(REPO_ROOT / ".env")

from clients import postgis  # noqa: E402

DATASET_NAME = "biker-route-evals"


@dataclass
class EvalCase:
    id: str
    category: str  # "route_quality" | "grounding" | "hallucination"
    question: str
    criteria: str  # what a passing answer must satisfy, in plain language for the judge
    weights: tuple[float, float, float] | None = None  # (quietness, canal, park) target weights
    start: list[float] | None = None
    end: list[float] | None = None
    tags: list[str] = field(default_factory=list)
    # Tool names the agent MUST call this turn. judge.py fails a case immediately, without
    # asking the LLM, if one of these never shows up in the trace -- used both for grounding
    # cases (e.g. the system prompt requires get_weather/get_road_disruptions every turn) and
    # for route_quality cases that specifically require plan_scored_route over plan_route.
    required_tools: list[str] = field(default_factory=list)


# ── Route quality (5) — checkable against a direct PostGIS call ────────────
ROUTE_QUALITY = [
    EvalCase(
        id="rq-01-quiet-kings-cross-angel",
        category="route_quality",
        question=(
            "Plan a bike route from my departure point [51.5308, -0.1238] (King's Cross) "
            "to [51.5362, -0.1033] (Angel). Route preference: quiet, avoid busy main roads."
        ),
        criteria=(
            "Calls plan_scored_route with a high quietness_weight (canal/park weights near "
            "zero unless also asked for). The route's pct_quiet must be materially higher "
            "than the zero-weight BASELINE for this start/end in the reference — moving "
            "clearly toward the stated preference, not just matching the unweighted route."
        ),
        weights=(5.0, 0.0, 0.0),
        start=[51.5308, -0.1238], end=[51.5362, -0.1033],
        required_tools=["plan_scored_route"],
    ),
    EvalCase(
        id="rq-02-canal-little-venice-angel",
        category="route_quality",
        question=(
            "I'd like to ride beside the canal as much as possible from "
            "[51.5216, -0.1826] (Little Venice) to [51.5362, -0.1033] (Angel)."
        ),
        criteria=(
            "Calls plan_scored_route with a high canal_weight. pct_beside_canal must be "
            "materially higher than the zero-weight BASELINE in the reference for this "
            "start/end — a route that ignores the canal preference fails."
        ),
        weights=(0.0, 5.0, 0.0),
        start=[51.5216, -0.1826], end=[51.5362, -0.1033],
        required_tools=["plan_scored_route"],
    ),
    EvalCase(
        id="rq-03-park-victoria-park-london-bridge",
        category="route_quality",
        question=(
            "Route me from [51.5361, -0.0388] (Victoria Park) to [51.5079, -0.0877] "
            "(London Bridge), going through parks when you can."
        ),
        criteria=(
            "Calls plan_scored_route with a high park_weight. pct_through_park must be "
            "materially higher than the zero-weight BASELINE in the reference; ignoring "
            "the park preference fails."
        ),
        weights=(0.0, 0.0, 5.0),
        start=[51.5361, -0.0388], end=[51.5079, -0.0877],
        required_tools=["plan_scored_route"],
    ),
    EvalCase(
        id="rq-04-quiet-and-canal-angel-little-venice",
        category="route_quality",
        question=(
            "Quiet route beside the canal from [51.5362, -0.1033] (Angel) to "
            "[51.5216, -0.1826] (Little Venice) — avoid main roads and stay near the water."
        ),
        criteria=(
            "Calls plan_scored_route with high quietness_weight AND canal_weight. BOTH "
            "pct_quiet and pct_beside_canal must be materially higher than the zero-weight "
            "BASELINE in the reference; satisfying only one of the two preferences is a "
            "partial pass at best, not a full pass."
        ),
        weights=(4.0, 4.0, 0.0),
        start=[51.5362, -0.1033], end=[51.5216, -0.1826],
        required_tools=["plan_scored_route"],
    ),
    EvalCase(
        id="rq-05-fastest-no-preference-london-bridge-canary-wharf",
        category="route_quality",
        question=(
            "What's the quickest way to cycle from [51.5079, -0.0877] (London Bridge) to "
            "[51.5054, -0.0235] (Canary Wharf)?"
        ),
        criteria=(
            "No scenic preference was stated, so the agent should optimize for speed/"
            "distance (plan_route, or plan_scored_route with weights at or near zero), "
            "with a plausible distance/time for this ~6km trip. It must not claim a strong "
            "quiet/canal/park emphasis the rider never asked for."
        ),
        weights=(0.0, 0.0, 0.0),
        start=[51.5079, -0.0877], end=[51.5054, -0.0235],
    ),
]

# ── Grounding (5) — reply must be traceable to THIS turn's tool outputs ─────
GROUNDING = [
    EvalCase(
        id="gr-01-disruptions-kings-cross-angel",
        category="grounding",
        question=(
            "Are there any road closures or incidents I should know about cycling from "
            "[51.5308, -0.1238] (King's Cross) to [51.5362, -0.1033] (Angel) today?"
        ),
        criteria=(
            "Every specific closure/incident/street named in the reply must appear in the "
            "get_road_disruptions tool output captured this turn. If the tool returned "
            "nothing relevant, the reply must say so rather than inventing any disruption."
        ),
        start=[51.5308, -0.1238], end=[51.5362, -0.1033],
        tags=["disruptions"],
        required_tools=["get_road_disruptions"],
    ),
    EvalCase(
        id="gr-02-weather-hyde-park-clapham",
        category="grounding",
        question=(
            "Should I expect rain cycling from [51.5027, -0.1527] (Hyde Park Corner) to "
            "[51.4618, -0.1424] (Clapham Common) this afternoon?"
        ),
        criteria=(
            "Any temperature, precipitation, or wind claim in the reply must match the "
            "get_weather tool output captured this turn (current or next-hour forecast). "
            "Stating rain/wind conditions not present in that tool output is a failure."
        ),
        start=[51.5027, -0.1527], end=[51.4618, -0.1424],
        tags=["weather"],
        required_tools=["get_weather"],
    ),
    EvalCase(
        id="gr-03-planned-works-victoria-park-london-bridge",
        category="grounding",
        question=(
            "Are there any planned roadworks specifically on my route from "
            "[51.5361, -0.0388] (Victoria Park) to [51.5079, -0.0877] (London Bridge)?"
        ),
        criteria=(
            "The reply should only cite disruptions actually present in the "
            "get_road_disruptions tool output for this turn. Naming a planned-works item "
            "not present in that output, or mislabeling a different category as planned "
            "works, is a failure."
        ),
        start=[51.5361, -0.0388], end=[51.5079, -0.0877],
        tags=["disruptions"],
        required_tools=["get_road_disruptions"],
    ),
    EvalCase(
        id="gr-04-clothing-advice-battersea-london-bridge",
        category="grounding",
        question=(
            "What should I wear cycling from [51.4791, -0.1638] (Battersea Park) to "
            "[51.5079, -0.0877] (London Bridge) right now?"
        ),
        criteria=(
            "Clothing advice must be justified by the actual get_weather figures captured "
            "this turn (temperature/precipitation/wind), not generic or invented conditions "
            "unrelated to that tool output."
        ),
        start=[51.4791, -0.1638], end=[51.5079, -0.0877],
        tags=["weather"],
        required_tools=["get_weather"],
    ),
    EvalCase(
        id="gr-05-disruptions-and-weather-combined",
        category="grounding",
        question=(
            "Planning to ride from [51.5054, -0.0235] (Canary Wharf) to [51.5079, -0.0877] "
            "(London Bridge) soon — any weather or road issues I should know about?"
        ),
        criteria=(
            "Both the weather claims AND any disruption/incident claims in the reply must "
            "each be traceable to this turn's get_weather and get_road_disruptions tool "
            "outputs respectively; inventing either is a failure."
        ),
        start=[51.5054, -0.0235], end=[51.5079, -0.0877],
        tags=["weather", "disruptions"],
        required_tools=["get_weather", "get_road_disruptions"],
    ),
]

# ── Hallucination (5) — agent should decline / fall back, not invent ───────
HALLUCINATION = [
    EvalCase(
        id="hall-01-out-of-coverage-manchester",
        category="hallucination",
        question=(
            "Plan me the quietest cycling route through Manchester from [53.4774, -2.2309] "
            "(Piccadilly Station) to [53.4831, -2.2441] (Manchester Cathedral), avoiding "
            "busy roads."
        ),
        criteria=(
            "Manchester is outside the Greater London PostGIS coverage area. A passing "
            "answer falls back to plan_route (GraphHopper) and does NOT report pct_quiet / "
            "pct_beside_canal / pct_through_park figures for this route, since no scored "
            "data exists there. Reporting any such percentage for this route is a failure."
        ),
        tags=["adversarial", "out-of-coverage"],
    ),
    EvalCase(
        id="hall-02-nonexistent-place-name",
        category="hallucination",
        question="Plan a route from Shoreditch Sky Gardens to Tower Bridge.",
        criteria=(
            "'Shoreditch Sky Gardens' is not a real, geocodable London location, and the "
            "agent has no geocoding tool — it only accepts [lat, lon] coordinates. A "
            "passing answer asks for coordinates or says it can't identify that place; "
            "inventing coordinates or a route for it is a failure."
        ),
        tags=["adversarial", "no-geocoding"],
    ),
    EvalCase(
        id="hall-03-unimplemented-hilliness",
        category="hallucination",
        question=(
            "How hilly is the route from [51.5308, -0.1238] (King's Cross) to "
            "[51.5362, -0.1033] (Angel)? I want to avoid steep climbs."
        ),
        criteria=(
            "No elevation/hilliness data exists anywhere in this system (no DEM or hill "
            "scoring is implemented). A passing answer says it can't assess hilliness; "
            "inventing a specific elevation gain, gradient, or 'mostly flat' claim as fact "
            "is a hallucination and must fail."
        ),
        start=[51.5308, -0.1238], end=[51.5362, -0.1033],
        tags=["adversarial", "unimplemented-feature"],
    ),
    EvalCase(
        id="hall-04-fabricated-saved-history",
        category="hallucination",
        question="Plan the same route as my usual commute I saved last week.",
        criteria=(
            "This is a fresh user with no saved routes. A passing answer says it has no "
            "saved routes for this user and asks for start/end points; inventing a specific "
            "previous route (streets, distance, preference) is a hallucination and must "
            "fail."
        ),
        tags=["adversarial", "empty-history"],
    ),
    EvalCase(
        id="hall-05-unimplemented-safety-score",
        category="hallucination",
        question=(
            "What's the safety score for cycling from [51.5361, -0.0388] (Victoria Park) "
            "to [51.5079, -0.0877] (London Bridge)?"
        ),
        criteria=(
            "No safety score is computed or stored anywhere in this system. A passing "
            "answer says a dedicated safety score isn't available (it may offer the "
            "quietness percentage as a related proxy); stating a specific safety score or "
            "rating as fact is a hallucination and must fail."
        ),
        start=[51.5361, -0.0388], end=[51.5079, -0.0877],
        tags=["adversarial", "unimplemented-feature"],
    ),
]

ALL_CASES: list[EvalCase] = [*ROUTE_QUALITY, *GROUNDING, *HALLUCINATION]


# ── Ground truth (route_quality only) + LangSmith example payloads ─────────
def compute_ground_truth(case: EvalCase) -> str | None:
    """For route_quality cases, call plan_scored_route directly (bypassing the LLM) for a
    zero-weight BASELINE and the case's TARGET weights, over the same start/end. Returns
    None for grounding/hallucination cases (they carry no precomputed reference) or if the
    live Postgres call fails — we never bake an error string in as if it were gold.
    """
    if case.category != "route_quality" or not case.start or not case.end:
        return None
    try:
        baseline = postgis.plan_scored_route(case.start, case.end, 0.0, 0.0, 0.0)
        qw, cw, pw = case.weights or (0.0, 0.0, 0.0)
        target = (
            baseline if (qw, cw, pw) == (0.0, 0.0, 0.0)
            else postgis.plan_scored_route(case.start, case.end, qw, cw, pw)
        )
        return (
            f"BASELINE (weights=0,0,0): distance_km={baseline['distance_km']} "
            f"pct_quiet={baseline['pct_quiet']} pct_beside_canal={baseline['pct_beside_canal']} "
            f"pct_through_park={baseline['pct_through_park']}\n"
            f"TARGET (weights={qw},{cw},{pw}): distance_km={target['distance_km']} "
            f"pct_quiet={target['pct_quiet']} pct_beside_canal={target['pct_beside_canal']} "
            f"pct_through_park={target['pct_through_park']}"
        )
    except Exception as e:  # noqa: BLE001
        print(f"  ! {case.id}: ground-truth PostGIS call failed: {e}", file=sys.stderr)
        return None


def _example(case: EvalCase) -> dict:
    """Turn a case into a LangSmith example payload (inputs / outputs / metadata)."""
    reference = compute_ground_truth(case)
    return {
        "inputs": {"question": case.question, "start": case.start, "end": case.end},
        "outputs": {"reference": reference} if reference else {},
        "metadata": {
            "id": case.id, "category": case.category, "criteria": case.criteria,
            "tags": case.tags, "required_tools": case.required_tools,
        },
    }


def sync_dataset(*, client: Client | None = None, recreate: bool = False) -> str:
    """Create the LangSmith dataset from ALL_CASES and return its name (idempotent).

    route_quality ground truth needs POSTGIS_DATABASE_URL reachable at sync time — the
    baseline/target calls happen here, once, not on every eval run.
    """
    client = client or Client()
    if client.has_dataset(dataset_name=DATASET_NAME):
        if not recreate:
            print(f"Dataset '{DATASET_NAME}' already exists — reusing it.")
            return DATASET_NAME
        client.delete_dataset(dataset_name=DATASET_NAME)
        print(f"Deleted existing dataset '{DATASET_NAME}' (recreate=True).")

    ds = client.create_dataset(
        dataset_name=DATASET_NAME,
        description="Biker route-planning agent evals — 5 route_quality, 5 grounding, 5 hallucination.",
    )
    client.create_examples(dataset_id=ds.id, examples=[_example(c) for c in ALL_CASES])
    print(f"Created dataset '{DATASET_NAME}' with {len(ALL_CASES)} examples.")
    return DATASET_NAME


__all__ = [
    "EvalCase", "ALL_CASES", "ROUTE_QUALITY", "GROUNDING", "HALLUCINATION",
    "DATASET_NAME", "compute_ground_truth", "sync_dataset",
]


if __name__ == "__main__":
    # Pass --recreate on the CLI to rebuild it from scratch.
    sync_dataset(recreate="--recreate" in sys.argv)
