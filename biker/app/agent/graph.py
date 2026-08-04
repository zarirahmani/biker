"""
The multi-agent graph 

User's demand is decomposed into sub-tasks and each sub-task is assigned to a specialist agent. 
The agents communicate with each other and responses are aggregated and synthesized into a final response.

Topology: 
Supervisor
The supervisor reads the user's destination and decomposes the request into sub-tasks, 
which are then assigned to child nodes (specialist agents). Each specialist agent processes
its assigned sub-task and may further decompose it if necessary, creating additional child nodes. 
Once all sub-tasks are completed, the responses are sent back up the graph to the root node, 
which synthesizes them into a final response for the user.
`synthesize` emits a STRUCTURED, validated response (schemas.py).

Specilist Agents

1. Route Planner Specialist
    Simply calls 
        - GraphHopper     
        - pgrouting 


2. User History Specialist (if user has a profile)
    reads user's average speed, feedback and favorite route types
    (ex. User almost always prefers quiet routes, increase quietness weight)


3. Quiet Route Specialist
    - Residential roads (OpenStreetMap)
    - Cycleways (OpenStreetMap)
    - Parks and woods(OpenStreetMap): Percentage of route inside parks or woods
        Other features:
            Tree exposure
            Rivers and canals
            Gardens
            Greenways and traffic-free paths
            Scenic viewpoints

    - Traffic Proxies
        estimates traffic using proxies:
            - Road Classification
            - Speed Limit (OpenStreetMap): Higher speed roads usually indicate busier traffic.
            - Number of lanes (OpenStreetMap)
            - Bus Routes (OpenStreetMap)
            - Traffic Lights (OpenStreetMap): Many traffic lights often indicate larger junctions and busier roads.
            - Commercial land use (OpenStreetMap): Roads through shopping streets tend to be busier.
    - Junction Density (OpenStreetMap): Roads with many junctions often have more traffic.
        When you import OSM, you import nodes and edges, every intersection is a node. Suppose a route is 5 km and contains 40 intersections, 40 / 5 = 8 intersections per km. This becomes a feature.

4. Context Specialist
    weather
    TfL disruptions
    Time of day
    surface type (OSM)
    smoothness (OSM)

5. Hill Specialist that computes elevation gain, maximum gradient, average slope, calories.
    DEM
    PostGIS

    
6. Safety Specialist (optional)

7. ML Specialist (Random Forest)
    Predicts cycling time, expected average speed and expected effort

Every specialist will return a structured response and a score:

{
  "quietness_score": 88,
  "evidence": {
    "protected_cycleway_ratio": 0.72,
    "residential_road_ratio": 0.81,
    "junctions_per_km": 3.1,
    "inside_park": 18,
    "traffic_proxy": "low"
    }
}    

"""





import os
from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain.agents import create_agent
from langgraph.checkpoint.memory import MemorySaver

from agent.prompts import SYSTEM_PROMPT
from agent.tools import build_tools

# Models are addressed as "<provider>:<model>" (e.g. "anthropic:claude-opus-4-8",
# "openai:gpt-4o-mini"). init_chat_model dispatches to the right provider
# package and returns a plain BaseChatModel, so the rest of the agent never
# needs to know which provider is in use. Requires the matching API key
# (ANTHROPIC_API_KEY / OPENAI_API_KEY / ...) and its langchain-<provider>
# package to be installed.
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "openrouter:qwen/qwen3-vl-32b-instruct")

# In-memory checkpointer: conversation history survives for the life of this
# process, keyed by thread_id (we use the session_id from the request).
# Swap for langgraph.checkpoint.postgres.PostgresSaver once you have Postgres
# running, so history survives restarts.
_checkpointer = MemorySaver()


@lru_cache(maxsize=8)
def _get_model(model: str):
    return init_chat_model(model)


def build_agent(user_id: str, model: str | None = None, route_context: dict | None = None):
    """Build a react agent whose tools are scoped to the given user.

    model: a "<provider>:<model>" string, e.g. "openai:gpt-4o-mini".
    Defaults to DEFAULT_MODEL.
    """
    tools = build_tools(user_id, route_context)
    return create_agent(
        _get_model(model or DEFAULT_MODEL),
        tools,
        system_prompt=SYSTEM_PROMPT,
        checkpointer=_checkpointer,
    )
