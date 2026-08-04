# Biker — Presentation Outline

~10–12 slides, aimed at a course tutor evaluating both the AI/agent engineering
and the software engineering maturity behind it. Each slide lists its purpose
and what to actually put on it — build these in Figma, then bring them into
Keynote as separate slides so Magic Move can animate the shared elements
(titles, the architecture diagram, the phone mockup) between them.

---

### 1. Title
**Purpose:** set the scene in one line.
- "Biker — an AI cycling assistant that plans routes the way a local would."
- Subtitle: London, PostGIS-scored routing, LangGraph agent.
- Good spot for a hero animation (Motion/AE) if you're doing one — a route
  line drawing itself across a London map is the obvious motif.

### 2. The problem
**Purpose:** justify why this exists before showing what it does.
- Standard routing (Google/Apple Maps) optimizes for time/distance only.
- Cyclists actually care about: quiet streets, weather, road closures,
  canals/parks, personal risk tolerance.
- One line: "Fastest isn't always what a cyclist wants."

### 3. What it does (product view)
**Purpose:** the elevator pitch, no architecture yet.
- Chat-based route planning: "quiet route to Camden Lock, avoid the rain."
- Screenshot/mockup of the phone UI (build this in Figma — the bottom sheet
  + map is the money shot).

### 4. High-level architecture
**Purpose:** one diagram, the whole system, no deep mechanism yet.
- Use **Fig. 1** from `architecture-diagrams.html` (system architecture — 4 layers).
- FastAPI backend → LangGraph agent → Postgres/PostGIS+pgRouting → Mapbox frontend.
- Talking point: layers 1-2 are plumbing (no intelligence); every real
  decision happens in the agent layer; layer 4 is just where the tool calls
  land. Keep this simple — save the real mechanism for slide 6.

### 5. The agent: supervisor + specialist
**Purpose:** show you understand agent design, not just "we used an LLM."
- Use **Fig. 2** from `architecture-diagrams.html` (the request lifecycle).
- Talking point: the supervisor's routing decision is *deterministic Python*
  today, not a wasted LLM call — because there's only one specialist. The
  graph shape is what matters: adding a second specialist later is additive,
  not a rewrite.

### 6. How scored routing actually works
**Purpose:** the technical centerpiece — this is the part worth defending in Q&A.
- Use **Fig. 3** from `architecture-diagrams.html` (the cost-mechanism comparison).
- Walk through the formula on-screen: `cost = length × (1 + weight × (1 − score))`.
- The punchline: the LLM never touches the cost calculation — it only picks
  three numbers (0–5). Everything from there is plain SQL + Dijkstra.
- This is the slide most likely to get a good technical question — know the
  formula cold.

### 7. Live demo
**Purpose:** prove it actually works, not just slides.
- Either live on your phone (bike.biker-app.uk, Add to Home Screen) or a
  pre-recorded clip if live demos make you nervous.
- Script: ask for a route, show it re-route when you add "avoid busy roads,"
  show the weather/disruption line in the reply.
- Keep it under 60–90 seconds — a demo that drags loses the room.

### 8. Mobile experience
**Purpose:** show product polish, not just backend engineering.
- Installable PWA (Add to Home Screen → full-screen, no browser chrome).
- Google Maps-style draggable bottom sheet — mention *why* (screen real
  estate for the map vs. controls), not just that it exists.

### 9. Deployment
**Purpose:** show this runs somewhere real, not just on localhost.
- Docker container on a GCP e2-micro VM, Cloudflare Tunnel for HTTPS without
  opening firewall ports.
- One honest line about constraints: "1GB RAM VM — we had to bound the
  routing query to a bounding box around start/end, or it'd OOM."
  Engineering judgment under real constraints is good material for a course
  presentation.

### 10. Evaluation
**Purpose:** show you're testing an LLM system properly, not just eyeballing it.
- LLM-judge harness via LangSmith: `route_quality` (checked against a
  computed baseline, not just the model's word), `grounding` (reply claims
  vs. actual tool output), `hallucination` (adversarial cases).
- One line on why `route_quality` has a real computed reference instead of
  trusting the judge blind: "it can't rot when the prompt changes."

### 11. What's next
**Purpose:** show self-awareness about scope, not oversell what exists.
- More specialists (hill, safety, ML) — the architecture already supports it.
- Richer OSM traffic proxies (junction density) feeding the quietness score.
- Be honest: "up to three route alternatives" and personalized ranking are
  not built yet.

### 12. Thank you / questions
- Repo link if you're allowed to share it, or just your name/contact.
