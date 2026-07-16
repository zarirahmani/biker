import os

import requests

API_KEY = os.getenv("GRAPHOPPER_API_KEY")


def plan_route(
    start: list, end: list, preference: str = "fastest", alternatives: bool = False
) -> list[dict]:
    """Fetch cycling route(s) between two [lat, lon] points from GraphHopper.

    Returns a list of routes, each with distance/time plus the route as a
    list of [lat, lon] points. Pass alternatives=True to ask GraphHopper for
    multiple distinct route options instead of just the single best one.
    """
    url = (
        "https://graphhopper.com/api/1/route"
        f"?point={start[0]},{start[1]}&point={end[0]},{end[1]}"
        f"&vehicle=bike&points_encoded=false&key={API_KEY}"
    )
    if alternatives:
        url += "&algorithm=alternative_route"

    response = requests.get(url, timeout=20)
    response.raise_for_status()
    data = response.json()

    routes = []
    for path in data["paths"]:
        coords = path["points"]["coordinates"]
        routes.append(
            {
                "distance_km": round(path["distance"] / 1000, 2),
                "time_min": round(path["time"] / 60000, 2),
                "route": [[c[1], c[0]] for c in coords],
            }
        )
    return routes
