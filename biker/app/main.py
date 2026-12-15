
import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dotenv import load_dotenv

from fastapi.middleware.cors import CORSMiddleware

# Lets `from agent... / from db...` resolve as top-level packages regardless
# of the process's cwd -- needed since uvicorn (per the README) is run as
# `uvicorn biker.app.main:app` from the repo root, not from inside biker/app.
sys.path.insert(0, str(Path(__file__).resolve().parent))

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(ENV_PATH)

MAPBOX_TOKEN = os.getenv("MAPBOX_TOKEN", "")

# /chat is public, so a caller-chosen model would let anyone spend our API
# credit on an expensive one. Off unless enabled for local model comparisons.
ALLOW_MODEL_OVERRIDE = os.getenv("ALLOW_MODEL_OVERRIDE", "").lower() in ("1", "true")

from agent.graph import run_turn
from db import init_db
from voice import router as voice_router

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # allow all for now
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(voice_router)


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
    # Explicit no-cache: Cloudflare (and browsers) otherwise apply a default
    # cache lifetime to .js files, which defeats bumping CACHE_NAME on deploy
    # -- clients could keep running a stale service worker for hours.
    return FileResponse(
        REPO_ROOT / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/privacy")
def serve_privacy_policy():
    return FileResponse(REPO_ROOT / "privacy.html")


@app.get("/config")
def get_config():
    return {"mapbox_token": MAPBOX_TOKEN}


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class ChatRequest(BaseModel):
    session_id: str  # ties conversation memory + route history to one user/session
    message: str
    model: str | None = None  # needs ALLOW_MODEL_OVERRIDE; defaults to DEFAULT_MODEL
    location: Location | None = None  # rider's current position, if they share it


@app.post("/chat")
def chat(req: ChatRequest):
    # Plain `def`, not `async def`: run_turn blocks for seconds (LLM + routing
    # query), so FastAPI must run it in its threadpool. On the event loop it
    # would freeze every other request, page loads included.
    if req.model and not ALLOW_MODEL_OVERRIDE:
        raise HTTPException(status_code=403, detail="Choosing a model is disabled on this server.")
    try:
        result = run_turn(
            session_id=req.session_id,
            message=req.message,
            model=req.model,
            location=(req.location.lat, req.location.lon) if req.location else None,
        )
    except ImportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"reply": result["reply"], "routes": result["routes"]}
