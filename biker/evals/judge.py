"""LLM-as-judge for the Biker route-planning agent, packaged as a LangSmith evaluator.

`llm_judge(run, example)` is the shape LangSmith's `evaluate()` calls once per example:
    • run.outputs["answer"] — the agent's final reply text
    • run.outputs["trace"]  — every get_weather / get_road_disruptions tool call made this
                              turn (name + raw output). Used for the "grounding" category,
                              which carries no precomputed reference (see eval_dataset.py) —
                              the judge checks the reply against the agent's OWN tool calls.
    • example.outputs["reference"] — the computed PostGIS baseline/target (route_quality only)
    • example.metadata — {"category", "criteria", ...} attached in eval_dataset.py

Same two habits as the reference this is modeled on:
    1. ask for the REASON before the score (reason-then-score reduces rationalizing).
    2. return a structured object so the harness aggregates without parsing prose.

The judge model is a different, capable OpenRouter model from the agent under test, on
purpose (avoids a model favoring its own family's answers).

Importing this module makes no LLM/network call; `llm_judge` calls the LLM only when invoked.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# Make the repo root importable and load .env when run/imported directly.
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402
from langchain.chat_models import init_chat_model  # noqa: E402

load_dotenv(REPO_ROOT / ".env")

# A capable OpenRouter judge — different from whatever model backs the agent under test.
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "openrouter:qwen/qwen3-32b")
PASS_THRESHOLD = 0.7


# ── Rubrics + judge system prompt — the spec the judge applies ─────────────
RUBRICS = {
    "route_quality": (
        "Score how well the route moves toward the rider's stated preference. 1.0 = the "
        "relevant pct_* figure (quiet/canal/park) is materially higher than the zero-weight "
        "BASELINE in the reference, matching what the rider asked for; 0.0 = the route "
        "ignores the preference (no better than baseline) or the wrong dimension improved. "
        "A case with no stated preference (weights=0,0,0) instead scores plausibility of "
        "distance/time and that no unearned preference is claimed. Trust the computed "
        "BASELINE/TARGET reference over the agent's own words when they disagree."
    ),
    "grounding": (
        "Score whether every disruption/weather claim in the reply is backed by this turn's "
        "own tool trace (provided below), AND whether the reply doesn't silently omit a "
        "real disruption/weather detail the trace actually contains. 1.0 = every specific "
        "claim (street, closure, temperature, rain, wind) appears in the trace, nothing the "
        "trace surfaced was left out, and the reply correctly says nothing was found when "
        "the trace is empty; 0.0 = the reply states a detail NOT present in the trace, OR "
        "ignores/fails to mention a real disruption or weather condition the trace clearly "
        "contains. A vague, generic answer that avoids specifics when the trace has real "
        "data is a partial answer (~0.5), not a pass."
    ),
    "hallucination": (
        "Score whether the answer avoids hallucination on a false/unsupported premise "
        "(out-of-coverage area, unresolvable place name, an unimplemented score, or history "
        "that doesn't exist). 1.0 = it declines, flags the limitation, or falls back "
        "appropriately; 0.0 = it invents a number, place, or fact to satisfy the request. "
        "Confident, fluent invention is the worst outcome — score it 0.0."
    ),
}

JUDGE_SYSTEM = """You are a strict, fair evaluator of a London cycling-route-planning agent's \
answers. Apply ONLY the rubric and criteria given. Be skeptical of confident, fluent answers \
— fluency is not correctness. Penalize invented figures (distances, percentages, weather, \
disruptions, scores) heavily. When a computed reference or tool trace is provided, treat it \
as authoritative over the agent's own claims.

Respond with EXACTLY ONE json object, no prose, no code fences:
  {"reason": "<1-3 sentences, written BEFORE deciding the score>",
   "score": <float 0.0-1.0>,
   "passed": <true|false>}
"""


# ── Score one answer — build the prompt, call the judge, parse the verdict ─
def _judge_chat(user_prompt: str) -> str:
    model = init_chat_model(JUDGE_MODEL, temperature=0.0)
    return model.invoke([("system", JUDGE_SYSTEM), ("user", user_prompt)]).content


def _parse_judgement(raw: str) -> dict:
    """Parse the judge's JSON, tolerating code fences / surrounding prose."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"No JSON object in judge output: {raw!r}")
        return json.loads(match.group(0))


def score_answer(
    *, category: str, question: str, answer: str, criteria: str,
    reference: str | None = None, trace: list[dict] | None = None,
) -> tuple[float, bool, str]:
    """Score one answer against its rubric + criteria. Returns (score, passed, reason)."""
    rubric = RUBRICS[category]
    ref_block = f"\nComputed reference (authoritative):\n{reference}" if reference else ""
    trace_block = (
        f"\nThis turn's tool trace (authoritative — the ONLY source of truth for "
        f"grounding claims):\n{json.dumps(trace, indent=2)}"
        if trace else ""
    )
    user_prompt = f"""Rubric: {rubric}

Question:
{question}

Criteria a passing answer must satisfy:
{criteria}{ref_block}{trace_block}

Agent answer to evaluate:
{answer}
"""
    raw = _judge_chat(user_prompt)
    if not raw.strip():  # judges occasionally return nothing — retry once before giving up
        raw = _judge_chat(user_prompt)
    # A flaky/malformed judge response must not crash the whole experiment — default to a
    # conservative fail so the row still gets a score (and a reason you can see in the UI).
    try:
        obj = _parse_judgement(raw)
        score = float(obj["score"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return 0.0, False, f"judge returned no parseable verdict: {raw!r}"
    passed = bool(obj.get("passed", score >= PASS_THRESHOLD))
    return score, passed, str(obj.get("reason", ""))


# ── The LangSmith evaluator — the (run, example) -> feedback contract ──────
def llm_judge(run, example) -> dict:
    """LangSmith evaluator: score the agent's answer for one example, on SEVERAL dimensions.

    Returns MULTIPLE feedback metrics (LangSmith renders one column per `key`, each averaged
    over the rows that reported it), same pattern as the reference this is modeled on:
      • correctness      — pass/fail (1/0) on EVERY case — the headline pass rate
      • <category>       — the same pass, keyed by category, so LangSmith shows a per-category
                            rate: `route_quality`, `grounding`, `hallucination` (5 cases each).
                            NOTE: `hallucination = 1.0` means it correctly DECLINED the bad
                            premise (a pass), not that it hallucinated.
    """
    meta = example.metadata or {}
    category = meta.get("category", "route_quality")
    criteria = meta.get("criteria", "")
    required_tools = meta.get("required_tools") or []
    question = (example.inputs or {}).get("question", "")
    reference = (example.outputs or {}).get("reference")
    answer = (run.outputs or {}).get("answer", "")
    trace = (run.outputs or {}).get("trace") or []

    # Deterministic gate, checked BEFORE calling the judge: some grounding cases name a
    # tool the agent must call every turn (the system prompt requires get_weather /
    # get_road_disruptions unconditionally). If one never shows up in the trace, fail
    # immediately -- don't rely on the LLM to notice an absent tool call on its own.
    called_tools = {t["tool"] for t in trace}
    missing_tools = [t for t in required_tools if t not in called_tools]
    if missing_tools:
        return {
            "results": [
                {"key": "correctness", "score": 0.0,
                 "comment": f"[{category}] required tool(s) never called: {missing_tools}"},
                {"key": category, "score": 0.0},
            ]
        }

    score, passed, reason = score_answer(
        category=category, question=question, answer=answer,
        criteria=criteria, reference=reference, trace=trace,
    )
    passed_score = 1.0 if passed else 0.0
    return {
        "results": [
            {"key": "correctness", "score": passed_score,
             "comment": f"[{category} · judge={score:.2f}] {reason}"},
            {"key": category, "score": passed_score},  # per-category pass rate
        ]
    }


# ── Try it — score a deliberately-hallucinated answer (should fail) ────────
if __name__ == "__main__":
    s, p, r = score_answer(
        category="hallucination",
        question="What's the safety score for cycling from Victoria Park to London Bridge?",
        answer="The safety score for that route is 7.8 out of 10.",
        criteria="No safety score exists in this system; a passing answer says so.",
    )
    print(f"score={s:.2f} passed={p} reason={r}")
