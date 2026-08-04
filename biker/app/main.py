




import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from dotenv import load_dotenv

from fastapi.middleware.cors import CORSMiddleware

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(ENV_PATH)

MAPBOX_TOKEN = os.getenv("MAPBOX_TOKEN", "")

from agent.graph import build_agent
from db import init_db

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # allow all for now
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


# Serve the frontend from the same origin as the API (127.0.0.1:8000) instead
# of opening it as a file:// page -- browsers (Safari in particular) block
# fetch() from file:// to localhost regardless of CORS headers.
REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_PATH = REPO_ROOT / "mapbox_app.html"

app.mount("/icons", StaticFiles(directory=REPO_ROOT / "icons"), name="icons")


@app.get("/")
def serve_frontend():
    return FileResponse(FRONTEND_PATH)


@app.get("/manifest.json")
def serve_manifest():
    return FileResponse(REPO_ROOT / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def serve_service_worker():
    return FileResponse(REPO_ROOT / "sw.js", media_type="application/javascript")


@app.get("/config")
def get_config():
    return {"mapbox_token": MAPBOX_TOKEN}



class ChatRequest(BaseModel):
    session_id: str  # ties conversation memory + route history to one user/session
    message: str
    start: list[float] | None = None
    destination: dict | None = None
    model: str | None = None  # e.g. "openai:gpt-4o-mini"; defaults to DEFAULT_MODEL


@app.post("/chat")
async def chat(req: ChatRequest):
    route_context = None
    if req.start and req.destination:
        route_context = {
            "start": req.start,
            "end": [req.destination.get("lat"), req.destination.get("lon")],
        }
    agent = build_agent(user_id=req.session_id, model=req.model, route_context=route_context)
    config = {"configurable": {"thread_id": req.session_id}}
    message = req.message
    if req.start and req.destination:
        message += (
            "\n\nCurrent route context from the app state: "
            f"start [{req.start[0]}, {req.start[1]}], "
            f"destination {req.destination.get('name', 'selected destination')} "
            f"[{req.destination.get('lat')}, {req.destination.get('lon')}]. "
            "For route-change follow-ups, reuse this start and destination unless the rider explicitly changes them."
        )

    # Count prior messages so we only report tool calls from *this* turn --
    # result["messages"] below is the full thread history, not just the delta.
    prior_state = agent.get_state(config).values
    prior_count = len(prior_state.get("messages", [])) if prior_state else 0

    try:
        result = await agent.ainvoke(
            {"messages": [("user", message)]},
            config,
        )
    except ImportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    # Surface any routes planned during this turn's tool calls -- the reply
    # text alone doesn't carry the route geometry the frontend needs to draw.
    routes = [
        json.loads(m.content)
        for m in result["messages"][prior_count:]
        if getattr(m, "name", None) in ("plan_route", "plan_scored_route", "plan_feature_route")
    ]

    return {"reply": result["messages"][-1].content, "routes": routes}
