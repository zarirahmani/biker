# Biker

Biker is a London cycling assistant that helps riders choose routes with more
context than a standard map directions result. It combines route planning,
weather, transport disruption data, conversation memory, and a Mapbox UI so a
user can ask for a ride that is not only fast, but also quieter, flatter,
safer, or more scenic.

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
- A LangChain/LangGraph-backed agent with session-scoped conversation memory.
- Tool calls for GraphHopper cycling routes, Open-Meteo weather, TfL road
  disruptions, and local route history.
- A SQLite-backed `route_history` table, with optional `DATABASE_URL` support
  for moving to Postgres.
- A Mapbox frontend that lets users choose departure and destination points,
  select route preference chips, chat with the agent, and draw returned route
  geometry on the map.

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

### Proposed Data Sources

- **OpenStreetMap**: road class, cycleways, residential roads, parks, woods,
  rivers, canals, greenways, land use, lanes, speed limits, junction density,
  traffic lights, surface, and smoothness.
- **Elevation/DEM Data**: elevation gain, average slope, maximum gradient, and
  hill difficulty.
- **PostGIS/pgRouting**: local spatial analysis, custom route scoring, and
  routing alternatives beyond the external routing API.
- **User Feedback**: accepted routes, rejected routes, preferred route types,
  reported comfort, and actual ride time where available.

## Agent Specification

### Supervisor Agent

The supervisor reads the user's request, identifies missing information, chooses
which tools or specialists are needed, and synthesizes the final response. It
should always consider route geometry, weather, and road disruptions before
answering a complete route-planning request.

Current behavior is implemented as a tool-using chat agent. The intended
multi-agent design is documented in `biker/app/agent/graph.py` and can evolve
into specialist nodes that return structured scores and evidence.

Inputs:

- Departure point.
- Selected destination.
- Selected route preferences.
- Conversation history and previous route candidates.

Outputs:

- Up to three route recommendations.
- A concise explanation of the best route and its tradeoffs.
- Structured route metadata for the map.

### Route Planner Specialist

Responsibilities:

- Generate cycling routes between `[lat, lon]` points.
- Return route geometry, distance, and estimated travel time.
- Support preferences such as fastest, shortest, quiet, scenic, flat, or hilly.

Current implementation:

- Calls GraphHopper for a bike route.
- Returns one route with `distance_km`, `time_min`, and route coordinates.

Future implementation:

- Add pgRouting alternatives.
- Generate multiple candidate routes for different preference profiles.
- Score each candidate before the supervisor recommends one.

### Context Specialist

Responsibilities:

- Fetch current weather at the route location.
- Fetch next-hour forecast conditions.
- Warn about rain probability above 30% or wind above 30 km/h.
- Check TfL road disruptions and mention only relevant closures or affected
  roads.
- Include time of day when scoring route suitability.
- Include OSM surface type and smoothness once local OSM data is available.

Current implementation:

- Calls Open-Meteo for weather.
- Calls TfL for active road disruptions.

### User History Specialist

Responsibilities:

- Read a user's recent planned or accepted routes.
- Personalize route choices based on recurring preferences.
- Save a route only when the user explicitly accepts it.

Current implementation:

- Reads and writes route history in the local database.
- Scopes history by `session_id`/user id.

Future implementation:

- Learn preference weights from accepted routes and feedback.
- Use favorite route types, typical speed, and tolerance for hills or traffic.

### Quiet Route Specialist

Responsibilities:

- Estimate how calm or stressful a route is.
- Score residential road ratio, protected cycleway ratio, park/wood exposure,
  tree exposure, rivers/canals, gardens, greenways, traffic-free paths, scenic
  viewpoints, junction density, and traffic proxies.
- Estimate traffic using OSM-derived proxies such as road classification, speed
  limit, number of lanes, bus routes, traffic lights, commercial land use, and
  junction density.

Junction density is computed from imported OSM nodes and edges. For example, if
a 5 km route contains 40 intersections, the route has 8 intersections per km.
Higher junction density often suggests more stopping, turning, and traffic
interaction.

Potential evidence schema:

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

### Hill Specialist

Responsibilities:

- Estimate elevation gain, maximum gradient, average slope, calories, and
  effort.
- Flag routes that are meaningfully hillier than alternatives.
- Support flat-route and hilly-training preferences.

Future data dependencies:

- DEM/elevation data.
- PostGIS route sampling.

### Safety Specialist

Responsibilities:

- Detect route segments likely to feel unsafe or stressful.
- Penalize major roads, high-speed roads, multi-lane roads, complex junctions,
  and heavy commercial corridors.
- Reward protected cycleways, quiet streets, parks, and traffic-free paths.

This specialist is optional for the first version but useful once richer OSM and
historical incident data are available.

### ML Specialist

Responsibilities:

- Predict cycling time, expected average speed, and expected effort.
- Use route features, weather, hills, user history, and feedback.

Proposed model:

- Random Forest or gradient-boosted tree model for interpretable tabular route
  features.

## Capabilities

Implemented:

- Natural-language route requests.
- Map-based departure and destination selection through Mapbox geocoding.
- Preference chips for quiet, fast, scenic, flat, parks/woods, hilly, avoid
  traffic, and no-rush routes.
- Cycling route planning through GraphHopper.
- Weather-aware route responses.
- TfL road disruption checks.
- Session-scoped conversation memory.
- User route history storage after explicit acceptance.
- Route drawing on the Mapbox map.

Planned:

- Up to three colored route alternatives on the map.
- Structured specialist scoring.
- Quietness, safety, hill, and scenic scores.
- OSM-derived traffic and comfort proxies.
- Personalized route ranking.
- Follow-up updates that reuse the existing destination, previous routes, and
  selected preferences instead of restarting.
- Evaluation dashboards and regression test route sets.

## Evaluation Plan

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

Configure the required API keys in the local environment:

- `MAPBOX_TOKEN`
- `GRAPHOPPER_API_KEY`
- `TFL_APP_KEY`
- `DEFAULT_MODEL`
- Provider key for the selected model, such as `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, or an OpenRouter-compatible key.

Start the backend:

```bash
uvicorn biker.app.main:app --reload
```

Then open the app in a browser:

```text
http://127.0.0.1:8000
```

To spawn it directly in an external browser from the terminal, keep the backend
running and use one of the following commands in a second terminal:

```bash
# macOS
open http://127.0.0.1:8000

# Linux
xdg-open http://127.0.0.1:8000

# Windows PowerShell
Start-Process http://127.0.0.1:8000
```
