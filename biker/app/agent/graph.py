"""
Biker's routing agent -- a LangGraph StateGraph with a supervisor and one
specialist


Topology:
    supervisor --(route)--> route_planner specialist --> supervisor --> synthesize

The supervisor's routing "decision" is based on one specialist -- it's plain Python,
not an LLM call. `synthesize` is likewise a passthrough: with a single specialist,
its findings already ARE the answer, so there's no second LLM call combining multiple 
specialists' output the way a multi-specialist system would need.

Conversation memory lives on the route_planner specialist's own
checkpointer (see specialist.py), keyed by session_id. This outer graph
runs fresh state every turn -- gathered/next/hops are per-turn bookkeeping,
not something that should bleed across turns.

Public API:
    build_graph()   -> a compiled LangGraph runnable (no checkpointer needed --
                        the specialist owns conversation memory)
    run_turn(...)   -> {"reply": str, "routes": list[dict]}   (the entrypoint main.py calls)
"""

from typing import Annotated, TypedDict

from langgraph.graph import END, StateGraph

from agent.specialist import SPECIALISTS

# Safety cap so a bug can't loop forever. One more hop than there are
# specialists, same margin as a multi-specialist system would use.
MAX_SPECIALIST_HOPS = len(SPECIALISTS) + 1


def _merge(left: dict, right: dict) -> dict:
    return {**left, **right}


class BikerState(TypedDict):
    message: str  # the rider's message this turn
    user_id: str  # session_id -- scopes tool access + specialist conversation memory
    model: str | None  # optional model override
    location: tuple[float, float] | None  # rider's current (lat, lon), if shared
    gathered: Annotated[dict[str, str], _merge]  # specialist name -> findings
    routes: list[dict]  # route geometry/stats for the frontend to draw
    trace: list[dict]  # every tool call this turn (name + output), for evals
    next: str  # routing decision: a specialist name or "synthesize"
    hops: int  # how many specialists we've run (loop guard)
    reply: str  # the final reply


def supervisor(state: BikerState) -> dict:
    """Route to the specialist, or to synthesis once it's run.

    With exactly one specialist there's nothing to choose between -- this
    is deterministic Python, not an LLM call, unlike a multi-specialist
    supervisor that has to pick among several real options.
    """
    done = list(state["gathered"].keys())
    remaining = [k for k in SPECIALISTS if k not in done]
    if not remaining or state.get("hops", 0) >= MAX_SPECIALIST_HOPS:
        return {"next": "synthesize"}
    return {"next": remaining[0]}


def run_specialist(state: BikerState) -> dict:
    """Run whichever specialist the supervisor selected; record its findings."""
    key = state["next"]
    findings, routes, trace = SPECIALISTS[key].run(
        state["message"], state["user_id"], state.get("model"), state.get("location")
    )
    return {"gathered": {key: findings}, "routes": routes, "trace": trace, "hops": state.get("hops", 0) + 1}


def synthesize(state: BikerState) -> dict:
    """Combine gathered findings into the final reply.

    With one specialist, its findings already are a complete, coherent
    answer -- so this is a passthrough, not a second LLM call re-combining
    output the way a multi-specialist synthesis step would need to.
    """
    findings = next(iter(state["gathered"].values()), "Where would you like to go?")
    return {"reply": findings}


def route(state: BikerState) -> str:
    """Conditional edge: map state['next'] to a node name or synthesis."""
    return "specialist" if state["next"] in SPECIALISTS else "synthesize"


def build_graph():
    """Wire nodes + edges. No checkpointer here -- the route_planner
    specialist owns conversation memory on its own thread (session_id)."""
    g = StateGraph(BikerState)
    g.add_node("supervisor", supervisor)
    g.add_node("specialist", run_specialist)
    g.add_node("synthesize", synthesize)

    g.set_entry_point("supervisor")
    g.add_conditional_edges("supervisor", route, {"specialist": "specialist", "synthesize": "synthesize"})
    g.add_edge("specialist", "supervisor")  # back to the supervisor (only matters once >1 specialist)
    g.add_edge("synthesize", END)
    return g.compile()


def run_turn(
    session_id: str,
    message: str,
    model: str | None = None,
    location: tuple[float, float] | None = None,
) -> dict:
    """Main entrypoint: run the graph for one turn.

    Returns {"reply", "routes", "trace"} -- main.py's /chat only exposes
    reply/routes to the frontend; trace (every tool call this turn) is for
    biker/evals/dataset.py's required_tools gate and the "grounding" category.
    """
    graph = build_graph()
    initial: BikerState = {
        "message": message,
        "user_id": session_id,
        "model": model,
        "location": location,
        "gathered": {},
        "routes": [],
        "trace": [],
        "next": "",
        "hops": 0,
        "reply": "",
    }
    out = graph.invoke(initial)
    return {"reply": out["reply"], "routes": out["routes"], "trace": out["trace"]}
