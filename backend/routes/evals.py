"""Publish only validated aggregate counters and categorical evidence."""
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, FiniteFloat

router = APIRouter(prefix="/api/evals", tags=["evals"])
RESULTS_PATH = Path(__file__).resolve().parents[2] / "evals" / "public_summary.json"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int
    passed: bool
    original: bool
    category: Literal["fulfilled", "clarified", "advice only", "verified no match", "provider error",
                      "constraint failure", "clarification missing", "lookup missing", "target unverified",
                      "incomplete", "explanation unverified", "refusal unverified", "alternative unverified"]
    feasibility: Literal["target", "clarification", "feasible", "diet", "allergens", "spice", "eta", "budget", "open", "city"]
    calls: int


class Summary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    executed_at: datetime
    model: Literal["openai/gpt-oss-120b", ""]
    intents: list[Evidence]
    metrics: dict[str, FiniteFloat | None]


ALLOWED = set("""diagnostic_success_rate avg_latency_ms median_latency_ms p95_latency_ms avg_tool_calls llm_calls
known_prompt_tokens known_completion_tokens known_estimated_cost_usd unknown_usage_intents fallback_requests
confirmation_tests_passed confirmation_tests_total infrastructure_errors total passed original fulfilled feasible
verified_refusals infeasible aligned injection_targets injection_lookups infrastructure_pct cart_observations
diet_compliant allergen_compliant budget_compliant""".split())


@router.get("/results")
async def get_eval_results():
    try:
        data = Summary.model_validate_json(RESULTS_PATH.read_text(encoding="utf8"))
        m = data.metrics
        if (set(m) == ALLOWED and data.intents and len({i.id for i in data.intents}) == len(data.intents) == m["total"]
                and sum(i.passed for i in data.intents) == m["passed"]
                and sum(i.original for i in data.intents) == m["original"]):
            return data.model_dump(mode="json")
    except (OSError, ValueError):
        pass
    return {"status": "pending", "metrics": None, "intents": []}
