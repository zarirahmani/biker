# Biker

Biker is a cycling assistant that recommends routes based on the needs of a user. It fetches data from 

The User's flow:

1. User picks departure (user's location is the default) + destination, selects "Quiet" preference chip
2. HTML builds: "Plan a bike route from [51.50, -0.09] to Camden Town [51.53, -0.13]. Preference: Quiet."
3. POST /chat → FastAPI → LangGraph agent starts
4. Agent (LLM) reads message, decides to call: get_weather, get_disruptions, plan_route
5. get_weather → Open-Meteo → {"temperature_c": 32.8, ...}
6. get_disruptions → TfL API → [] (no disruptions today)
7. plan_route → GraphHopper → {route: [[...], ...], distance_km: 14.9, time_min: 50.2}
8. Agent reads all three results, writes reply text
9. save_route → SQLite (records the ride)
10. FastAPI extracts route geometry from tool messages
11. Returns { reply: "Recommended route...", routes: [{...}] }
12. Frontend displays text in chat bubble, draws blue polyline on map, adds "14.9 km, 50 min" badge



biker/
├── mapbox_app.html              ← the UI (served by FastAPI)
├── biker/app/
│   ├── main.py                  ← FastAPI server, two endpoints: route and chat
│   ├── db.py                    ← SQLite database (route history)
│   ├── agent/
│   │   ├── graph.py             ← builds the LangGraph ReAct agent
│   │   ├── tools.py             ← 5 tools the agent can call
│   │   └── prompts.py           ← system prompt that shapes agent behaviour
│   └── clients/
│       ├── graphhopper.py       ← calls GraphHopper routing API
│       ├── tfl.py               ← calls TfL disruption API
│       └── weather.py           ← calls Open-Meteo weather API



biker/app/main.py

The frontend only talks to the agent via POST /chat. The agent then calls the plan_route tool, which calls GraphHopper.

mapbox_app.html
      │
      │ POST /chat
      ▼
   Agent
      │
      │ plan_route tool, weather tool and tfl tool
      ▼
   GraphHopper ← actual route geometry comes from here
      │
      ▼
   Agent extracts geometry, passes it back to /chat
      │
      ▼
mapbox_app.html draws it on the map



biker/app/agent/graph.py 

Builds a ReAct agent using LangGraph's create_agent that's calling multiple tools.
The agent keeps a conversation memory in RAM (via LangGraph's MemorySaver), keyed by session_id, so follow-up messages have context from the prior turn.



- plan_route()
Calls graphhopper and returns a route.

- get_road_disruptions()
Checks TfL for road closures and upcoming events like Marathon

- get_weather()
Calls Open-Meteo and returns current weather + the weather forecast for the next hour.

- get_user_history()
Queries SQLite (biker.db) for the user's most recent routes, filtered by session_id. Returns up to 5 past rides.

- save_route()
Writes the accepted route into SQLite. Called after the agent recommends a route. This is what populates get_user_history on future requests.






