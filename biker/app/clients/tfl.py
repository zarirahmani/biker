import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


TFL_BASE = "https://api.tfl.gov.uk"
APP_KEY = os.getenv("TFL_APP_KEY")

# The real category values TfL returns (confirmed against /Road/Meta/Categories)
# -- "RoadClosure"/"Incident"/etc used in an earlier version of this filter
# don't exist in the live API and matched nothing.
_ALL_CATEGORIES = [
    "Hazard(s)", "Infrastructure Issue", "Special and Planned Events",
    "Traffic Incidents", "Traffic Volume", "Works", "modernisation",
    "cyclesuperhighway",
]


def _normalise(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _auth_params() -> Dict[str, str]:
    return {"app_key": APP_KEY}


def _fetch_disruptions() -> List[Dict]:
    params = {**_auth_params(), "stripContent": "true"}
    r = requests.get(f"{TFL_BASE}/Road/all/Disruption", params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def get_road_disruptions(categories: List[str] = None) -> List[Dict]:
    """Return active road closures, incidents, planned works and events on TfL roads.

    Defaults to all categories most relevant to cyclists.
    """
    keep_categories = {_normalise(c) for c in (categories or _ALL_CATEGORIES)}

    results = []
    for d in _fetch_disruptions():
        if _normalise(d.get("category", "")) not in keep_categories:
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


def get_closed_segments(
    min_lon: float, min_lat: float, max_lon: float, max_lat: float
) -> List[List[Tuple[float, float]]]:
    """Return the geometry of currently fully-closed street segments within a
    bounding box, as a list of [(lon, lat), ...] polylines.

    Used by plan_scored_route to route around closures rather than through
    them -- unlike get_road_disruptions this is keyed off each street's own
    `closure` status ("Closed"), not the disruption's category, since a
    disruption can list one closed street alongside others that are merely
    restricted.
    """
    segments: List[List[Tuple[float, float]]] = []
    try:
        disruptions = _fetch_disruptions()
    except requests.RequestException:
        return segments  # best-effort: route without closure-avoidance rather than failing

    for d in disruptions:
        for street in d.get("streets", []):
            if (street.get("closure") or "").lower() != "closed":
                continue
            for seg in street.get("segments", []):
                line = seg.get("lineString")
                if not line:
                    continue
                try:
                    points = [(float(lon), float(lat)) for lon, lat in json.loads(line)]
                except (TypeError, ValueError):
                    continue
                if any(
                    min_lon <= lon <= max_lon and min_lat <= lat <= max_lat
                    for lon, lat in points
                ):
                    segments.append(points)

    return segments


def get_stop_disruptions(stop_point_id: str) -> Any:
    url = f"{TFL_BASE}/StopPoint/{stop_point_id}/Disruption"
    r = requests.get(url, params=_auth_params(), timeout=20)
    r.raise_for_status()
    return r.json()
