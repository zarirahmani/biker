import os
from pathlib import Path
import requests
from typing import Any, Dict, List

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


TFL_BASE = "https://api.tfl.gov.uk"
APP_KEY = os.getenv("TFL_APP_KEY")

def _auth_params() -> Dict[str, str]:
    return {"app_key": APP_KEY}


def get_road_disruptions(categories: List[str] = None) -> List[Dict]:
    """Return active road closures, incidents, planned works and events on TfL roads.

    Categories: RoadClosure, Incident, PlannedWorks, Event, UnplannedIncident.
    Defaults to all categories most relevant to cyclists.
    """
    params = {**_auth_params(), "stripContent": "true"}
    url = f"{TFL_BASE}/Road/all/Disruption"
    r = requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    disruptions = r.json()

    keep_categories = {c.lower() for c in (categories or [
        "roadclosure", "incident", "plannedworks", "event", "unplannedincident"
    ])}

    results = []
    for d in disruptions:
        cat = d.get("category", "").replace(" ", "").lower()
        if cat not in keep_categories:
            continue
        streets = [s.get("name") for s in d.get("streets", []) if s.get("name")]
        results.append({
            "category": d.get("category"),
            "location": d.get("location") or ", ".join(streets[:3]),
            "comments": (d.get("currentUpdate") or d.get("comments") or "")[:200],
            "start": d.get("startDateTime"),
            "end": d.get("endDateTime"),
            "streets": streets[:5],
        })

    return results


def get_stop_disruptions(stop_point_id: str) -> Any:
    url = f"{TFL_BASE}/StopPoint/{stop_point_id}/Disruption"
    r = requests.get(url, params=_auth_params(), timeout=20)
    r.raise_for_status()
    return r.json()
