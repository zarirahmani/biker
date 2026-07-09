




import json
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from dotenv import load_dotenv

from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

MAPBOX_TOKEN = os.getenv("MAPBOX_TOKEN", "")

from agent.graph import build_agent
from clients import graphhopper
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
FRONTEND_PATH = Path(__file__).resolve().parents[2] / "mapbox_app.html"


@app.get("/")
def serve_frontend():
    return FileResponse(FRONTEND_PATH)


@app.get("/config")
def get_config():
    return {"mapbox_token": MAPBOX_TOKEN}


# This tells FastAPI what API expects.
class RouteRequest(BaseModel):
    start: list
    end: list
    preference: str = "fastest"


@app.post("/route")
def get_route(req: RouteRequest):
    return graphhopper.plan_route(req.start, req.end, req.preference)


class ChatRequest(BaseModel):
    session_id: str  # ties conversation memory + route history to one user/session
    message: str
    model: str | None = None  # e.g. "openai:gpt-4o-mini"; defaults to DEFAULT_MODEL


@app.post("/chat")
async def chat(req: ChatRequest):
    agent = build_agent(user_id=req.session_id, model=req.model)
    config = {"configurable": {"thread_id": req.session_id}}

    # Count prior messages so we only report tool calls from *this* turn --
    # result["messages"] below is the full thread history, not just the delta.
    prior_state = agent.get_state(config).values
    prior_count = len(prior_state.get("messages", [])) if prior_state else 0

    result = await agent.ainvoke(
        {"messages": [("user", req.message)]},
        config,
    )

    # Surface any routes planned during this turn's tool calls -- the reply
    # text alone doesn't carry the route geometry the frontend needs to draw.
    routes = [
        json.loads(m.content)
        for m in result["messages"][prior_count:]
        if getattr(m, "name", None) == "plan_route"
    ]

    return {"reply": result["messages"][-1].content, "routes": routes}