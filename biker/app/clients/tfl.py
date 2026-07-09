import os
import requests
from typing import Any, Dict, List

from dotenv import load_dotenv
load_dotenv()


TFL_BASE = "https://api.tfl.gov.uk"
APP_KEY = os.getenv("TFL_APP_KEY")

def _auth_params() -> Dict[str, str]:
    return {"app_key": APP_KEY}

def get_line_status(modes: List[str] = None) -> Any:
    modes = modes or ["tube", "overground", "dlr", "bus"]
    mode_str = ",".join(modes)
    url = f"{TFL_BASE}/Line/Mode/{mode_str}/Status"
    r = requests.get(url, params=_auth_params(), timeout=20)
    r.raise_for_status()
    return r.json()

def get_stop_disruptions(stop_point_id: str) -> Any:
    url = f"{TFL_BASE}/StopPoint/{stop_point_id}/Disruption"
    r = requests.get(url, params=_auth_params(), timeout=20)
    r.raise_for_status()
    return r.json()