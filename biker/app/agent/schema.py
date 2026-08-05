# A reference schema for the six tools defined in tools.py, in the same
# JSON-schema shape as explore_langgraph.py's TOOL_SCHEMAS (the
# {"type": "function", "function": {name, description, parameters}} shape
# every tool-calling LLM API expects).
#
# This is documentation, not wiring: specialist.py doesn't import this file.
# LangChain's @tool decorator in tools.py already derives an equivalent
# schema at runtime from each function's docstring and type hints -- the
# same thing explore_langgraph.py's step 6 describes ("wrapped as
# shared.llm.run_tool_loop"). Keep this file in sync with tools.py by hand;
# nothing enforces that automatically.
#
# TOOL_SCHEMAS follows the standard OpenAI-compatible "parameters" shape,
# since that's the one field every provider's tool-calling API reads.
# There's no standard field for a tool's return shape, so that's documented
# separately in TOOL_RETURNS below, keyed by the same tool name.

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "plan_route",
        "description": (
            "Plan a cycling route between two [lat, lon] points via GraphHopper. "
            "Use outside Greater London, or when the rider has no scenic preference."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "start": {
                    "type": "array", "items": {"type": "number"},
                    "minItems": 2, "maxItems": 2,
                    "description": "[lat, lon] of the starting point.",
                },
                "end": {
                    "type": "array", "items": {"type": "number"},
                    "minItems": 2, "maxItems": 2,
                    "description": "[lat, lon] of the destination.",
                },
                "preference": {
                    "type": "string", "enum": ["fastest", "shortest"], "default": "fastest",
                },
            },
            "required": ["start", "end"],
        },
    }},
    {"type": "function", "function": {
        "name": "plan_scored_route",
        "description": (
            "Plan a personalised cycling route over the self-hosted Greater London "
            "PostGIS/pgRouting graph, scored by rider preference. Only covers Greater "
            "London -- use plan_route outside that area. Set weights (0 = don't care, "
            "5 = strongly prefer) based on what the rider asked for."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "start": {
                    "type": "array", "items": {"type": "number"},
                    "minItems": 2, "maxItems": 2,
                    "description": "[lat, lon] of the starting point.",
                },
                "end": {
                    "type": "array", "items": {"type": "number"},
                    "minItems": 2, "maxItems": 2,
                    "description": "[lat, lon] of the destination.",
                },
                "quietness_weight": {
                    "type": "number", "minimum": 0, "maximum": 5, "default": 0.0,
                    "description": "Prefer residential/traffic-free roads over busy ones.",
                },
                "canal_weight": {
                    "type": "number", "minimum": 0, "maximum": 5, "default": 0.0,
                    "description": "Prefer riding beside a canal or river.",
                },
                "park_weight": {
                    "type": "number", "minimum": 0, "maximum": 5, "default": 0.0,
                    "description": "Prefer routes that pass through a park.",
                },
            },
            "required": ["start", "end"],
        },
    }},
    {"type": "function", "function": {
        "name": "get_road_disruptions",
        "description": (
            "Check active road closures, incidents, planned works, and events on "
            "TfL-managed roads in London. Call this whenever planning a cycling route "
            "to warn the rider of roads that may be closed or affected."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "categories": {
                    "type": "array", "items": {"type": "string"},
                    "description": (
                        "TfL disruption categories to include. Defaults to all: "
                        "Hazard(s), Infrastructure Issue, Special and Planned Events, "
                        "Traffic Incidents, Traffic Volume, Works, modernisation, "
                        "cyclesuperhighway."
                    ),
                },
            },
            "required": [],
        },
    }},
    {"type": "function", "function": {
        "name": "get_weather",
        "description": "Get current weather (temperature, precipitation, wind) at a point.",
        "parameters": {
            "type": "object",
            "properties": {
                "lat": {"type": "number", "description": "Latitude."},
                "lon": {"type": "number", "description": "Longitude."},
            },
            "required": ["lat", "lon"],
        },
    }},
    {"type": "function", "function": {
        "name": "get_user_history",
        "description": "Get this rider's most recent planned routes, most recent first.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 5, "minimum": 1},
            },
            "required": [],
        },
    }},
    {"type": "function", "function": {
        "name": "save_route",
        "description": (
            "Save a route the rider explicitly accepted, for future personalization. "
            "Never call this automatically after just planning a route."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "start": {
                    "type": "array", "items": {"type": "number"},
                    "minItems": 2, "maxItems": 2,
                    "description": "[lat, lon] of the starting point.",
                },
                "end": {
                    "type": "array", "items": {"type": "number"},
                    "minItems": 2, "maxItems": 2,
                    "description": "[lat, lon] of the destination.",
                },
                "distance_km": {"type": "number"},
                "time_min": {"type": "number"},
                "preference": {
                    "type": "string", "default": "fastest",
                    "description": "Free-text label for what was planned, e.g. \"fastest\" or \"quiet\".",
                },
            },
            "required": ["start", "end", "distance_km", "time_min"],
        },
    }},
]


# Return shapes, by tool name -- not part of any tool-calling API's schema,
# kept here only so a reader (or a test) has one place to check what each
# tool actually hands back to the model.
TOOL_RETURNS = {
    "plan_route": {
        "type": "object",
        "properties": {
            "distance_km": {"type": "number"},
            "time_min": {"type": "number"},
            "route": {
                "type": "array",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "description": "Polyline as a list of [lat, lon] points.",
            },
        },
    },
    "plan_scored_route": {
        "type": "object",
        "properties": {
            "distance_km": {"type": "number"},
            "time_min": {"type": "number"},
            "route": {
                "type": "array",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "description": "Polyline as a list of [lat, lon] points.",
            },
            "pct_quiet": {"type": "number", "description": "% of route length classed as quiet."},
            "pct_beside_canal": {"type": "number", "description": "% of route length beside a canal/river."},
            "pct_through_park": {"type": "number", "description": "% of route length through a park."},
        },
    },
    "get_road_disruptions": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "location": {"type": "string"},
                "comments": {"type": "string", "description": "Truncated to 200 chars."},
                "start": {"type": "string", "description": "ISO 8601 datetime."},
                "end": {"type": "string", "description": "ISO 8601 datetime."},
                "streets": {"type": "array", "items": {"type": "string"}, "description": "Up to 5 names."},
            },
        },
    },
    "get_weather": {
        "type": "object",
        "properties": {
            "current": {
                "type": "object",
                "properties": {
                    "temperature_c": {"type": "number"},
                    "precipitation_mm": {"type": "number"},
                    "wind_speed_kmh": {"type": "number"},
                    "weather_code": {"type": "integer"},
                },
            },
            "next_hour_forecast": {
                "type": "object",
                "description": "Omitted if the next hourly slot couldn't be found.",
                "properties": {
                    "temperature_c": {"type": "number"},
                    "precipitation_probability_pct": {"type": "number"},
                    "precipitation_mm": {"type": "number"},
                    "wind_speed_kmh": {"type": "number"},
                    "weather_code": {"type": "integer"},
                },
            },
        },
    },
    "get_user_history": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "start": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "end": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "preference": {"type": "string"},
                "distance_km": {"type": "number"},
                "time_min": {"type": "number"},
                "created_at": {"type": "string", "description": "ISO 8601 datetime."},
            },
        },
    },
    "save_route": {
        "type": "string",
        "description": "Literal \"saved\" on success.",
    },
}
