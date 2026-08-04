from langchain_core.tools import tool

from clients import graphhopper, postgis, tfl, weather
from db import RouteHistory, get_session


def build_tools(user_id: str, route_context: dict | None = None) -> list:
    """Build the agent's tools, bound to the requesting user.

    Binding user_id via closure (rather than trusting the model to pass it
    as an argument) keeps history reads/writes scoped to the right user.
    """

    def route_points(start: list | None, end: list | None) -> tuple[list, list]:
        context_start = route_context.get("start") if route_context else None
        context_end = route_context.get("end") if route_context else None
        if context_start and context_end and (not start or not end or start == end):
            return context_start, context_end
        return start, end

    @tool
    def plan_route(start: list, end: list, preference: str = "fastest") -> dict:
        """Plan a cycling route between two [lat, lon] points.

        preference: one of "fastest", "shortest".
        """
        start, end = route_points(start, end)
        return graphhopper.plan_route(start, end, preference)

    @tool
    def get_road_disruptions(categories: list[str] | None = None) -> list:
        """Check active road closures, incidents, planned works, and events on
        TfL-managed roads in London. Call this whenever planning a cycling route
        to warn the user of roads that may be closed or affected."""
        return tfl.get_road_disruptions(categories)

    @tool
    def get_weather(lat: float, lon: float) -> dict:
        """Get current weather (temperature, precipitation, wind) at a point."""
        return weather.get_current_weather(lat, lon)

    @tool
    def plan_scored_route(
        start: list,
        end: list,
        quietness_weight: float = 0.0,
        canal_weight: float = 0.0,
        park_weight: float = 0.0,
    ) -> dict:
        """Plan a personalised cycling route over the self-hosted Greater
        London routing graph (PostGIS/pgRouting), scored by rider preference.

        Only covers Greater London -- use `plan_route` outside that area.
        Set weights (0 = don't care, 5 = strongly prefer) based on what the
        rider actually asked for:
        - quietness_weight: prefer residential/traffic-free roads over busy ones.
        - canal_weight: prefer riding beside a canal or river.
        - park_weight: prefer routes that pass through a park.
        Returns distance_km, time_min, route ([lat, lon] points), and what
        percentage of the route is quiet / beside a canal / through a park.
        """
        start, end = route_points(start, end)
        return postgis.plan_scored_route(start, end, quietness_weight, canal_weight, park_weight)

    @tool
    def plan_feature_route(
        start: list,
        end: list,
        feature_name: str,
        feature_type: str | None = None,
        feature_weight: float = 5.0,
        quietness_weight: float = 0.0,
        park_weight: float = 0.0,
    ) -> dict:
        """Plan a cycling route that prefers staying near a named map feature.

        Use this when the rider names a specific geographic feature, for
        example River Thames, Regent's Canal, Victoria Park, Hudson River, or
        similar. feature_type can be waterway, park, trail, or omitted.
        Set feature_weight from 0 to 5 based on how strongly the rider wants
        the route to follow that named feature.
        """
        start, end = route_points(start, end)
        return postgis.plan_feature_route(
            start,
            end,
            feature_name,
            feature_type,
            feature_weight,
            quietness_weight,
            park_weight,
        )

    @tool
    def get_user_history(limit: int = 5) -> list[dict]:
        """Get this user's most recent planned routes, most recent first."""
        with get_session() as session:
            rows = (
                session.query(RouteHistory)
                .filter(RouteHistory.user_id == user_id)
                .order_by(RouteHistory.created_at.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "start": r.start,
                    "end": r.end,
                    "preference": r.preference,
                    "distance_km": r.distance_km,
                    "time_min": r.time_min,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    @tool
    def save_route(
        start: list, end: list, distance_km: float, time_min: float, preference: str = "fastest"
    ) -> str:
        """Save a route the user accepted, for future personalization."""
        with get_session() as session:
            session.add(
                RouteHistory(
                    user_id=user_id,
                    start=start,
                    end=end,
                    preference=preference,
                    distance_km=distance_km,
                    time_min=time_min,
                )
            )
            session.commit()
        return "saved"

    return [
        plan_route,
        plan_scored_route,
        plan_feature_route,
        get_road_disruptions,
        get_weather,
        get_user_history,
        save_route,
    ]
