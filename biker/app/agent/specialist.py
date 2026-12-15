"""Biker's specialist roster -- currently just one specialist: the Route Planner.

Mirrors the supervisor/specialist pattern: a specialist is a focused native
tool-calling loop (here, LangChain's `create_agent`) over a small, named
tool set. The supervisor (graph.py) routes to a specialist by name and
folds its findings into the final reply. With a single specialist, that
"routing decision" has no real ambiguity -- see graph.py's supervisor node.

Conversation memory (so a follow-up like "avoid hills" doesn't need to
repeat coordinates) lives on THIS specialist's own checkpointer, keyed by
session_id -- not on the outer graph, which runs fresh each turn.
"""

import json
import os
from dataclasses import dataclass
from functools import lru_cache

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.memory import MemorySaver

from agent.prompts import LOCATION_MESSAGE, LOCATION_PROMPT, SPECIALIST_PROMPT
from agent.tools import build_tools

DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "openrouter:deepseek/deepseek-v4.1-flash")

# In-memory, keyed by thread_id (session_id) -- conversation survives for the
# life of this process. Swap for PostgresSaver once history needs to survive
# restarts.
_checkpointer = MemorySaver()


@lru_cache(maxsize=8)
def _get_model(model: str):
    if model.startswith("openrouter:"):
        # Reasoning models (e.g. qwen3.7-plus) think by default: ~1,600 hidden
        # tokens and ~28s even for "hi", and the agent makes several model calls
        # per turn -- enough to blow Cloudflare's 100s limit (HTTP 524). Off
        # unless a model really needs it; voice turns need fast first replies.
        return init_chat_model(model, reasoning={"enabled": False})
    return init_chat_model(model)


@dataclass
class Specialist:
    name: str  # what the supervisor routes with
    description: str  # one line the supervisor reads when choosing a route

    def run(
        self,
        message: str,
        user_id: str,
        model: str | None = None,
        location: tuple[float, float] | None = None,
    ) -> tuple[str, list[dict], list[dict]]:
        """Run this specialist's own tool-calling loop for one turn.

        Returns (findings, routes, trace):
        - routes: any plan_route/plan_scored_route output from this turn, for the frontend to draw.
        - trace: every tool call from this turn (name + output), for evals to check the reply's
          claims against, and to gate on which tool actually ran (e.g. plan_scored_route vs
          plan_route -- see biker/evals/dataset.py's "route_quality" required_tools).
        """
        system_prompt = SPECIALIST_PROMPT
        if location:
            system_prompt += LOCATION_PROMPT
            message = LOCATION_MESSAGE.format(
                lat=location[0], lon=location[1], message=message
            )
        agent = create_agent(
            _get_model(model or DEFAULT_MODEL),
            build_tools(user_id),
            system_prompt=system_prompt,
            checkpointer=_checkpointer,
        )
        config = {"configurable": {"thread_id": user_id}}

        # Count prior messages so we only report tool calls from *this* turn --
        # result["messages"] below is the full thread history, not just the delta.
        prior_state = agent.get_state(config).values
        prior_count = len(prior_state.get("messages", [])) if prior_state else 0

        result = agent.invoke({"messages": [("user", message)]}, config)
        turn_messages = result["messages"][prior_count:]

        routes = [
            json.loads(m.content)
            for m in turn_messages
            if getattr(m, "name", None) in ("plan_route", "plan_scored_route")
        ]
        trace = [
            {"tool": m.name, "output": m.content}
            for m in turn_messages
            if getattr(m, "name", None) in (
                "get_weather", "get_road_disruptions", "plan_route", "plan_scored_route"
            )
        ]
        return result["messages"][-1].content, routes, trace


# -- the specialist roster the supervisor routes over -----------------------
SPECIALISTS: dict[str, Specialist] = {
    "route_planner": Specialist(
        name="route_planner",
        description=(
            "Plans cycling routes (fastest, or preference-scored for quiet/canal/park "
            "riding), checks weather and road disruptions, and saves routes the rider accepts."
        ),
    ),
}
