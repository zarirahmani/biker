# Biker — Narration Script (for Loom)

Written to be spoken, not read. Rough timing assumes a ~6-7 minute recording;
cut ruthlessly rather than rushing the delivery if you're over.

---

**[1. Title — 15s]**

"Hi, I'm going to walk you through Biker — a cycling assistant for London
that plans routes the way a local cyclist would think about them, not just
the fastest line from A to B."

**[2. The problem — 20s]**

"Standard routing apps optimize for time and distance. But if you actually
ride a bike in a city, you care about a lot more than that — is this road
quiet or terrifying, is it about to rain, is there a closure I don't know
about. That's the gap Biker is built to close."

**[3. What it does — 20s]**

"You chat with it in plain English — 'quiet route to Camden Lock, avoid the
rain' — and it comes back with a route, drawn on the map, along with weather
and disruption context. Here's what that looks like."

*(show phone mockup / screenshot)*

**[4. Architecture — 20s]**

"Under the hood, four layers: a Mapbox frontend, a FastAPI backend, a
LangGraph agent, and the data layer it calls out to — a self-hosted
Postgres/PostGIS routing graph plus a few external APIs. The first two
layers are just plumbing — every real decision happens in the agent. Let's
go one level deeper on that, and on the routing itself."

*(show Fig. 1)*

**[5. Agent architecture — 45s]**

"The agent is a supervisor and one specialist today. The supervisor routes
each message to the route-planner specialist, which is the piece that
actually has tools — it can call the router, check weather, check road
disruptions, save a route. Worth calling out: with only one specialist, the
supervisor's routing decision doesn't need an LLM call at all — it's just
plain Python, since there's nothing to actually choose between yet. What
matters is the shape of the graph — adding a second specialist later is
additive to this structure, not a rewrite."

*(show Fig. 2)*

**[6. The cost mechanism — 60s, this is the centerpiece]**

"Here's the part I actually want to defend in questions. When you say
'quiet route,' the model doesn't invent a path — it picks three numbers,
0 to 5, for how much you care about quietness, canals, and parks. Those
numbers get plugged into one formula, applied to every road segment in the
area:

cost equals length, times one plus weight, times one minus the segment's score.

So a busy road with a high quietness weight gets *inflated* — it looks
artificially long to the routing algorithm. A road that's already quiet
barely gets penalized at all. Then a completely standard shortest-path
algorithm runs on top of these fake, inflated numbers — and 'shortest path'
naturally becomes 'the path that matches what you asked for.' The model
never touches the cost calculation. It picks three numbers; everything
after that is deterministic SQL and Dijkstra's algorithm."

*(show Fig. 3 — walk through the two panels explicitly: "on the left, by
real distance, the busy road wins. On the right, once we weight quietness,
the *same two roads* — cost flips, and the quiet one wins, even though it's
physically longer.")*

**[7. Live demo — 60-90s]**

"Let me just show it working." *(demo on phone: ask for a route, add a
preference, show it update; point out the weather/disruption line in the
reply)*

**[8. Mobile — 20s]**

"It's installable on a phone as a PWA — no app store — and the layout is a
draggable bottom sheet, similar to Google Maps, so the map gets the screen
and the controls only take space when you need them."

**[9. Deployment — 30s]**

"It runs on a small GCP VM in Docker, behind a Cloudflare Tunnel — so it's
reachable over HTTPS without opening any firewall ports. One real constraint
we hit: this VM only has 1GB of RAM, and an early version of the routing
query scanned the *entire* graph — over a million rows — and OOM-killed
Postgres. The fix was bounding the query to a box around the start and end
points before running the expensive part."

**[10. Evaluation — 30s]**

"We don't just eyeball whether the agent is doing the right thing — there's
an LLM-judge eval harness through LangSmith, checking three things: does the
route actually get quieter when asked, is anything the agent says about
weather or disruptions actually grounded in what the tools returned, and
does it correctly refuse things it can't do — like scoring hills, which
aren't implemented yet."

**[11. What's next — 20s]**

"The architecture already supports adding more specialists — hills, safety
scoring, a learned time-prediction model — without restructuring what's
here. That's next."

**[12. Close — 10s]**

"That's Biker. Happy to take questions."

---

### Delivery notes
- Slide 6 is the one worth over-rehearsing — it's the most likely source of
  a real technical question ("why not just filter out busy roads?" — answer:
  weighting instead of filtering lets a *slightly* busy road still win if
  the alternative is a huge detour; a hard filter can't make that tradeoff).
- If asked "why not use Google's Directions API for this," the honest answer
  is: it doesn't expose weighted preference routing, and you don't own the
  cost function — self-hosting the graph is what makes the quiet/canal/park
  scoring possible at all.
