"""Run the Biker route-planning eval as a LangSmith experiment.

Flow:
    sync_dataset()                       -> the 'biker-route-evals' dataset (created once, reused)
    evaluate(run_real_agent, data=..., evaluators=[llm_judge])
        for each example: build_agent(...).invoke(...) -> {"answer", "trace", "routes"},
        then llm_judge scores it
    LangSmith records the run + per-category scores as a named EXPERIMENT
    we print the pass rate and exit non-zero below a threshold (wire this into CI the same
    way the reference project gates on it)

The agent is invoked directly (build_agent + .invoke), not over HTTP — unlike the /chat
endpoint, which only surfaces `reply` and planned `routes`, this gives the eval visibility into
EVERY tool call made this turn, including get_weather / get_road_disruptions, which the
"grounding" category needs to check the reply against.

Needs, in .env: LANGSMITH_API_KEY, OPENROUTER_API_KEY, POSTGIS_DATABASE_URL (reachable — the
agent calls plan_scored_route for several cases, and route_quality ground truth needs it too,
computed once inside sync_dataset()).

Run:
    python biker/evals/run_eval.py
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

# Put the repo root, biker/app (for `agent.graph`), AND this file's own folder on sys.path,
# mirroring the layout main.py relies on for `agent`/`clients`/`db` to resolve as top-level
# packages regardless of cwd.
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
APP_DIR = REPO_ROOT / "biker" / "app"
sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(HERE))  # for sibling modules: judge, dataset

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO_ROOT / ".env")

from langsmith import evaluate  # noqa: E402

from agent.graph import run_turn  # noqa: E402

from biker.evals.judge import llm_judge  # noqa: E402
from biker.evals.dataset import DATASET_NAME, sync_dataset  # noqa: E402

# None -> run_turn falls back to DEFAULT_MODEL (see agent/specialist.py); override via env to
# eval a specific model without touching the app's own default.
AGENT_MODEL = os.getenv("AGENT_MODEL")
# Minimum overall pass rate for the run to be considered green.
MIN_PASS_RATE = 0.80


# ── Target under test — inputs -> {"answer": ..., "trace": ..., "routes": ...} ──
def run_real_agent(inputs: dict) -> dict:
    """The real Biker agent (supervisor -> route_planner specialist). A fresh, unique
    session_id per example keeps history isolated between cases — required for the
    hallucination case that depends on a genuinely empty get_user_history for a brand-new user.
    """
    eval_user_id = f"eval-{uuid.uuid4().hex[:8]}"
    result = run_turn(session_id=eval_user_id, message=inputs["question"], model=AGENT_MODEL)
    return {"answer": result["reply"], "trace": result["trace"], "routes": result["routes"]}


# ── Score aggregation — mean of the judge's feedback = the pass rate ───────
def pass_rate(results) -> float:
    """Mean of the judge's `correctness` feedback across the experiment (0.0–1.0)."""
    scores: list[float] = []
    for row in results:
        for r in (row.get("evaluation_results") or {}).get("results", []):
            if r.key == "correctness" and r.score is not None:
                scores.append(float(r.score))
    return sum(scores) / len(scores) if scores else 0.0


if __name__ == "__main__":
    if not os.getenv("LANGSMITH_API_KEY"):
        print("Set LANGSMITH_API_KEY in .env (free at https://smith.langchain.com).", file=sys.stderr)
        sys.exit(2)

    sync_dataset()  # create-or-reuse the dataset in LangSmith

    print(f"\n=== biker agent ({AGENT_MODEL or 'default'}) over '{DATASET_NAME}' ===")
    results = evaluate(
        run_real_agent,
        data=DATASET_NAME,
        evaluators=[llm_judge],
        experiment_prefix="biker-route-agent",
        max_concurrency=2,  # each case is a multi-tool-call agent turn -- keep it gentle
        metadata={"agent_model": AGENT_MODEL or "default"},
    )
    rate = pass_rate(results)
    print(f"biker agent: {rate:.0%}  (threshold {MIN_PASS_RATE:.0%})")
    sys.exit(0 if rate >= MIN_PASS_RATE else 1)
