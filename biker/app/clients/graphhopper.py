import os

import requests

API_KEY = os.getenv("GRAPHOPPER_API_KEY")


def plan_route(start: list, end: list, preference: str = "fastest") -> dict:
    """Fetch a cycling route between two [lat, lon] points from GraphHopper.

    Returns distance/time plus the route as a list of [lat, lon] points.
    """
    url = (
        "https://graphhopper.com/api/1/route"
        f"?point={start[0]},{start[1]}&point={end[0]},{end[1]}"
        f"&vehicle=bike&points_encoded=false&key={API_KEY}"
    )

    response = requests.get(url, timeout=20)
    response.raise_for_status()
    data = response.json()

    path = data["paths"][0]
    coords = path["points"]["coordinates"]
    route = [[c[1], c[0]] for c in coords]

    return {
        "distance_km": round(path["distance"] / 1000, 2),
        "time_min": round(path["time"] / 60000, 2),
        "route": route,
    }
