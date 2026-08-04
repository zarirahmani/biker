# Biker

Biker is a London cycling assistant that helps riders choose routes with more
context than a standard map directions result. It combines route planning,
weather, transport disruption data, conversation memory, and a Mapbox UI so a
user can ask for a ride that is not only fast, but also quieter, flatter,
safer, or more scenic.

The app is available at: [bike.biker-app.uk](https://bike.biker-app.uk)

## Project Proposal

### Problem Statement

Cyclists in London often need to balance competing route goals: speed, safety,
traffic stress, hills, rain, wind, road closures, and personal comfort. Most
navigation tools optimize for distance or travel time, but those metrics do not
capture what many cyclists actually care about, especially when riding through
busy junctions, exposed roads, unfamiliar neighborhoods, or bad weather.

Biker proposes an agentic route-planning assistant that can:

- Interpret a user's natural-language cycling preferences.
- Plan a bike route between a departure point and destination.
- Check current weather and next-hour conditions before recommending a route.
- Check active London road disruptions before responding.
- Remember accepted routes for future personalization.
- Explain route tradeoffs briefly enough to be useful during trip planning.

The intended outcome is a route recommendation experience that feels closer to
asking a knowledgeable local cyclist than using a generic directions form.

### Current Implementation

The app currently includes:

- A FastAPI backend with a `/chat` endpoint.
- A LangGraph `StateGraph` agent: a supervisor routes each turn to the
  `route_planner` specialist (a LangChain `create_agent` tool-calling loop
  with its own session-scoped conversation memory), then a synthesis step
  produces the final reply. See `biker/app/agent/graph.py` and
  `agent/specialist.py`.
- Tool calls for GraphHopper cycling routes, a self-hosted PostGIS/pgRouting
  graph for preference-scored routing over Greater London, Open-Meteo
  weather, TfL road disruptions, and local route history.
- A SQLite-backed `route_history` table, with optional `DATABASE_URL` support
  for moving to Postgres.
- A Mapbox frontend (installable as a PWA) that lets users choose departure
  and destination points, select route preference chips, chat with the
  agent, and draw returned route geometry on the map. Uses a Google
  Maps-style draggable bottom sheet on narrow screens.
- An experimental native mobile app (`mobile/`, Flutter) covering the same
  core flow.

## Target User Flow

1. The agent starts by asking: "Where would you like to cycle?"
2. The user types a destination.
3. The app geocodes the destination. If several similar places exist, such as
   "Camden Town" and "Camden Market", the user selects the intended one.
4. After selection, the map zooms to the destination.
5. The agent asks: "What kind of route are you looking for?"
6. The user can select one or more route preferences:
   - Quiet
   - Fast
   - Scenic
   - Flat
   - Through parks or woods
   - Hilly
   - Avoid traffic
   - No rush
7. The supervisor receives the destination, departure point, and preferences,
   then decomposes the request across route-planning specialists.
8. The map shows up to three recommended routes, with different colors for
   different route types. For example, a quiet route may be shown in green with
   its expected cycling time.
9. The agent optionally explains the recommendation, such as: "I recommend the
   Quiet Route. It is six minutes longer than the fastest option but avoids
   major roads, uses protected cycle lanes for most of the journey, and passes
   through Victoria Park."
10. The user can continue with follow-ups such as "Can you avoid hills?" or use
    an "Avoid hills" option. The agent should not restart the flow; it should
    reuse the known destination, previous routes, and current preferences.

Using a multi-agent LangGraph design is mainly for learning and experimentation.
The same product behavior can be implemented with a single agent while the
specialist boundaries remain useful as design modules.

## Data Sources

### Implemented Data Sources

- **GraphHopper Routing API**: returns bike route distance, travel time, and
  line geometry.
- **Open-Meteo Forecast API**: returns current temperature, precipitation, wind,
  weather code, and next-hour forecast data.
- **Transport for London Road API**: returns road closures, incidents, planned
  works, events, and unplanned incidents on TfL-managed roads.
- **Mapbox Geocoding and Maps**: powers place search, departure/destination
  selection, basemap display, and route rendering.
- **Local Route History**: stores accepted routes by session/user id, including
  start, end, preference, distance, duration, and creation time.
- **OpenStreetMap + PostGIS/pgRouting**: a Greater London OSM extract, imported
  into a self-hosted Postgres/PostGIS/pgRouting instance, scored per road
  segment (`biker/db/migrations/001_score_columns.sql`) on:
  - `quietness_score`: road classification (residential/cycleway score high,
    primary/trunk score low).
  - `beside_canal_score`: spatial proximity to a river/canal.
  - `through_park_score`: whether the segment runs through a park.
  `plan_scored_route` weights these per rider preference via `pgr_dijkstra`.
  Only covers the imported Greater London extract; `plan_route` (GraphHopper)
  is the fallback outside that area.

### Proposed Data Sources

- **Elevation/DEM Data**: elevation gain, average slope, maximum gradient, and
  hill difficulty.
- **Richer OSM traffic proxies**: junction density, speed limits, lane count,
  bus routes, surface, and smoothness, feeding a more detailed safety/comfort
  score than the three scores above.
- **User Feedback**: accepted routes, rejected routes, preferred route types,
  reported comfort, and actual ride time where available.

## Agent Specification

Implemented as a LangGraph `StateGraph` (`biker/app/agent/graph.py`):
`supervisor --(route)--> route_planner specialist --> supervisor --> synthesize`.
With a single specialist, the supervisor's routing/synthesis steps are plain
Python, not LLM calls — see the module docstring in `graph.py` for why. Adding
a second specialist (e.g. one of the "Planned Specialists" below) means giving
the supervisor a real routing decision to make and `synthesize` a real
combination step; the graph shape already supports it.

### Supervisor

- Routes each turn to the `route_planner` specialist (the only one today).
- Turns the specialist's findings into the final reply (currently a
  passthrough, since there's nothing else to combine yet).

Inputs: the rider's message, plus session state (previous start/end/weights,
carried on the specialist's own conversation memory).

Outputs: the final reply text, plus route metadata for the map.

### Route Planner Specialist

Owns every tool the app currently has (`biker/app/agent/tools.py`):

- `plan_route`: GraphHopper — fastest/shortest, anywhere.
- `plan_scored_route`: self-hosted PostGIS/pgRouting graph, weighted by
  quietness/canal/park preference — Greater London only (falls back to
  `plan_route` outside that area or if the query fails).
- `get_weather` / `get_road_disruptions`: Open-Meteo + TfL, called on every
  complete routing request.
- `get_user_history` / `save_route`: reads/writes `route_history`, scoped by
  session id; saves only on explicit rider acceptance.

### Planned Specialists

Not yet separate graph nodes — richer versions of scoring `plan_scored_route`
already does in basic form (quietness/canal/park), or new capabilities
entirely:

**Quiet Route Specialist (richer)**: today's `quietness_score` is road
classification only (residential vs. primary/trunk). A richer version would
add junction density and traffic proxies:

```json
{
  "quietness_score": 88,
  "evidence": {
    "protected_cycleway_ratio": 0.72,
    "residential_road_ratio": 0.81,
    "junctions_per_km": 3.1,
    "inside_park": 18,
    "traffic_proxy": "low"
  }
}
```

Junction density: imported OSM nodes/edges give intersections per route — a
5 km route with 40 intersections is 8/km; higher usually means more
stopping/turning/traffic interaction.

**Hill Specialist**: elevation gain, max gradient, average slope, calories —
needs DEM/elevation data + PostGIS route sampling, neither in place yet.

**Safety Specialist**: penalize major/high-speed/multi-lane roads and complex
junctions; reward protected cycleways and traffic-free paths. Useful once
richer OSM + historical incident data are available.

**ML Specialist**: predict cycling time/effort from route features, weather,
hills, and history — a Random Forest or gradient-boosted tree over
interpretable tabular features.

## Capabilities

Implemented:

- Natural-language route requests, via a supervisor + route-planner
  specialist LangGraph agent.
- Map-based departure and destination selection through Mapbox geocoding.
- Preference chips for quiet, fast, scenic, flat, parks/woods, hilly, avoid
  traffic, and no-rush routes.
- Cycling route planning through GraphHopper, plus preference-scored routing
  (quiet/canal/park) over a self-hosted PostGIS/pgRouting graph for Greater
  London.
- Weather-aware route responses.
- TfL road disruption checks.
- Session-scoped conversation memory.
- User route history storage after explicit acceptance.
- Route drawing on the Mapbox map.
- Installable PWA with a mobile-optimized, Google Maps-style draggable
  bottom sheet.
- Experimental native mobile app (Flutter, `mobile/`).
- LLM-judge eval harness (`biker/evals/`, LangSmith) covering route quality,
  weather/disruption grounding, and hallucination resistance.

Planned:

- Up to three colored route alternatives on the map.
- Structured specialist scoring beyond quiet/canal/park (safety, hill, scenic).
- Richer OSM-derived traffic and comfort proxies (junction density, speed
  limits, etc.) feeding the quietness score.
- Personalized route ranking from route history.
- Regression test route sets and an evaluation dashboard beyond the current
  pass/fail CLI output.

## Evaluation Plan

**Implemented**: `biker/evals/` runs the real agent (`agent.graph.run_turn`) as a
LangSmith experiment over a fixed case set (`biker/evals/dataset.py`), scored
by an LLM judge (`biker/evals/judge.py`) across three categories —
`route_quality` (does the route measurably move toward the stated
preference, checked against a PostGIS-computed baseline/target, not just the
model's word for it), `grounding` (does the reply's weather/disruption
claims match what the tools actually returned this turn), and
`hallucination` (adversarial cases: out-of-area coordinates, unimplemented
scores, a fresh user's empty history). Run with `python biker/evals/eval.py`
(needs `LANGSMITH_API_KEY`, `OPENROUTER_API_KEY`, `POSTGIS_DATABASE_URL`).

The rest of this section is the broader, still-aspirational evaluation plan
this harness is one concrete piece of.

### Functional Evaluations

- Verify the agent asks for missing start or destination information.
- Verify every complete route request calls routing, weather, and road
  disruption tools before answering.
- Verify route responses include distance, time, and a short differentiating
  factor.
- Verify the map can display up to three route alternatives with distinct
  colors and expected cycling times.
- Verify follow-up requests such as "avoid hills" update the existing route
  context instead of restarting destination selection.
- Verify `save_route` is called only after explicit user acceptance.
- Verify route geometry returned by the backend renders correctly in the
  frontend.

### Data Quality Evaluations

- Compare GraphHopper route distance and duration against known routes.
- Check whether TfL disruptions are filtered to relevant active categories.
- Validate weather warnings against precipitation probability and wind-speed
  thresholds.
- For future OSM features, manually inspect sampled route segments for road
  class, cycleway tagging, parks, and junction counts.

### Route Quality Evaluations

- Build a benchmark set of London origin/destination pairs.
- Score each route on travel time, distance, quietness, hilliness, disruption
  exposure, and weather risk.
- Compare Biker's recommendation against baseline fastest-route output.
- Collect user ratings for comfort, perceived safety, and whether the chosen
  route matched the requested preference.

### Agent Evaluations

- Test single-turn route requests with clear coordinates.
- Test multi-turn flows where the user adds preferences such as "avoid hills"
  or "make it quieter."
- Test ambiguous destinations and missing departure points.
- Test adverse context, including rain, high wind, and road closures.
- Track hallucination risk by verifying that the agent only mentions
  disruptions returned by the TfL tool.

### Success Metrics

- Route requests complete without backend errors.
- Weather and disruption checks are included for complete route requests.
- Route recommendations are concise and preference-aware.
- Users accept recommended routes more often than baseline fastest routes.
- Future quiet/safety/hill scores correlate with human route ratings.

## Running Locally

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the required API keys in the local environment (see `.env.example`):

- `MAPBOX_TOKEN`
- `GRAPHOPPER_API_KEY`
- `TFL_APP_KEY`
- `DEFAULT_MODEL`
- Provider key for the selected model, such as `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, or an OpenRouter-compatible key.
- `POSTGIS_DATABASE_URL` — needed for `plan_scored_route` (quiet/canal/park
  routing). See `biker/db/setup_local_postgres.sh` (local) or
  `setup_gcloud_vm.sh` (a small remote Postgres+PostGIS+pgRouting VM), then
  `import_osm.sh` and `migrations/001_score_columns.sql`. Without it, routing
  still works via GraphHopper (`plan_route`), just without scored preferences.

Start the backend:

```bash
uvicorn biker.app.main:app --reload
```

Then open:

```text
http://127.0.0.1:8000
```

To test from a phone on the same network instead of just your own machine,
bind to all interfaces and use your machine's LAN IP:

```bash
uvicorn biker.app.main:app --host 0.0.0.0 --reload
```

```text
http://<your-lan-ip>:8000
```

The frontend is installable as a PWA (Add to Home Screen) once served this way.

### Mobile App (Flutter)

An experimental native rewrite lives in `mobile/`. It talks to the same
backend `/chat` and `/config` endpoints — point it at your backend with
`--dart-define=API_BASE=http://<host>:8000` (defaults to the Android
emulator's loopback alias, `10.0.2.2`). Building it also needs a **separate**
Mapbox *downloads* token (`MAPBOX_DOWNLOADS_TOKEN`, scope `Downloads:Read`,
different from the public `MAPBOX_TOKEN`) — set in `~/.gradle/gradle.properties`
for Android, `~/.netrc` for iOS. See `mobile/README.md`.

### Deployment

`Dockerfile` containerizes the backend (`uvicorn biker.app.main:app`) for
deployment onto a VM alongside the Postgres/PostGIS instance
(`biker/db/setup_gcloud_vm.sh`) — see that script's comments for the
e2-micro/1GB-RAM memory constraints this was built against.
