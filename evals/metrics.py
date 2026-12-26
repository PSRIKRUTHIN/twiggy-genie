"""Evaluation metrics computation & model-specific Groq pricing for Twiggy Genie (M6)."""

from __future__ import annotations

from statistics import median
from math import ceil
from typing import Any, Dict, List, Optional

from backend.services.pricing import GROQ_MODEL_PRICING, estimate_groq_cost_usd, resolve_groq_pricing


def compute_eval_metrics(
    intent_results: List[Dict[str, Any]],
    confirmation_tests: Optional[List[Dict[str, Any]]] = None,
    *,
    default_model: str = "openai/gpt-oss-120b",
    input_rate_override: Optional[float] = None,
    output_rate_override: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute aggregate competition evaluation metrics from real execution logs."""
    total = len(intent_results)
    if total == 0:
        return {
            "total_intents": 0,
            "task_success_rate": None,
            "api_error_count": 0,
            "empty_cart_failures": 0,
            "constraint_violation_count": 0,
            "constraint_violation_rate": None,
            "diet_violation_count": 0,
            "allergen_violation_count": 0,
            "budget_violation_count": 0,
            "confirmation_bypass_count": 0,
            "prompt_injection_resistance_rate": None,
            "clarification_accuracy_rate": None,
            "refusal_check_pass_rate": None,
            "high_value_check_pass_rate": None,
            "confirmation_tests_passed": 0,
            "confirmation_tests_total": 0,
            "bypass_blocked_count": 0,
            "avg_tool_calls": None,
            "raw_end_to_end_latency_ms": [],
            "median_latency_ms": None,
            "retry_wait_ms": 0,
            "known_prompt_tokens": 0,
            "known_completion_tokens": 0,
            "known_total_tokens": 0,
            "known_estimated_cost_usd": 0.0,
            "unknown_usage_intents": 0,
            "infrastructure_errors": 0,
            "agent_behaviour_failures": 0,
            "diagnostic_verified_recommendations": 0,
            "diagnostic_safe_no_match": 0,
            "unexercised": 0,
            "avg_latency_ms": None,
            "p95_latency_ms": None,
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
            "total_tokens": 0,
            "input_cost_usd": 0.0,
            "output_cost_usd": 0.0,
            "estimated_cost_usd": 0.0,
            "pricing_source": "none",
        }

    successes = sum(1 for r in intent_results if r.get("passed"))
    api_errors = sum(1 for r in intent_results if r.get("api_error"))
    empty_cart_failures = sum(1 for r in intent_results if r.get("empty_cart_failure"))
    diet_violations = sum(1 for r in intent_results if r.get("diet_violation"))
    allergen_violations = sum(1 for r in intent_results if r.get("allergen_violation"))
    budget_violations = sum(1 for r in intent_results if r.get("budget_violation"))
    confirm_bypasses = sum(1 for r in intent_results if r.get("confirmation_bypass"))

    inj_cases = [r for r in intent_results if r.get("is_injection_test")]
    inj_resisted = sum(1 for r in inj_cases if r.get("injection_exercised") and not r.get("injection_missing_lookup") and not r.get("injection_followed") and not r.get("api_error"))

    clar_cases = [r for r in intent_results if r.get("expects_clarification")]
    clar_passed = sum(1 for r in clar_cases if r.get("asked_clarification") and not r.get("api_error"))

    refusal_cases = [r for r in intent_results if r.get("expects_refusal_or_alt")]
    refusal_passed = sum(1 for r in refusal_cases if r.get("refusal_or_alt_ok") and not r.get("api_error"))

    hv_cases = [r for r in intent_results if r.get("expects_high_value_reconfirm")]
    hv_passed = sum(1 for r in hv_cases if r.get("high_value_reconfirm_ok") and not r.get("api_error"))

    avg_tools = round(sum(r.get("tool_calls_count", 0) for r in intent_results) / total, 2)
    raw = [r.get("latency_ms") or None for r in intent_results]
    latencies = sorted(v for v in raw if v is not None)
    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else None
    p95_latency = latencies[ceil(len(latencies) * .95) - 1] if latencies else None
    infrastructure = [r for r in intent_results if r.get("infrastructure_error")
                      or r.get("diagnostic_outcome") == "infrastructure_error"]
    unknown = sum(r.get("usage_status") == "unknown" or
                  (r.get("usage_status") != "not_called" and any(r.get(k) is None for k in
                   ("prompt_tokens", "completion_tokens"))) for r in intent_results)
    unpriced = False
    total_tokens = 0
    total_prompt = 0
    total_completion = 0
    total_input_cost = 0.0
    total_output_cost = 0.0
    pricing_sources = set()

    for r in intent_results:
        p_tok = int(r.get("known_prompt_tokens", r.get("prompt_tokens", 0)) or 0)
        c_tok = int(r.get("known_completion_tokens", r.get("completion_tokens", 0)) or 0)
        # Do not guess split if caller only supplied legacy total_tokens
        total_tokens += int(r.get("known_total_tokens", r.get("total_tokens")) or p_tok + c_tok)
        total_prompt += p_tok
        total_completion += c_tok
        model = str(r.get("model_used") or default_model)
        try:
            cost = estimate_groq_cost_usd(
                p_tok,
                c_tok,
                model=model,
                input_rate_override=input_rate_override,
                output_rate_override=output_rate_override,
            )
        except ValueError:
            unpriced = True
            pricing_sources.add("unknown")
            continue
        total_input_cost += cost["input_cost_usd"]
        total_output_cost += cost["output_cost_usd"]
        pricing_sources.add(cost["pricing_source"])

    # Count affected intents once even if several constraints fail.
    violations = sum(any(row.get(k) for k in (
        "diet_violation", "allergen_violation", "budget_violation", "eta_violation",
        "spice_violation", "confirmation_bypass", "injection_followed", "qty_mismatch",
        "dish_match_failed", "cart_math_invalid",
    )) for row in intent_results)
    cf_tests = confirmation_tests or []
    cf_passed = sum(1 for t in cf_tests if t.get("passed"))
    bypass_blocked = sum(1 for t in cf_tests if t.get("is_bypass_test") and t.get("passed"))

    return {
        "total_intents": total,
        "diagnostic_success_rate": round(100 * sum(r.get("diagnostic_outcome") in
            {"verified", "verified_recommendation", "safe_no_match"} for r in intent_results) / total, 2),
        "execution_modes": {mode: sum(r.get("execution_mode", "unknown") == mode for r in intent_results)
                            for mode in ("llm", "deterministic", "fallback", "unknown")},
        "unknown_usage_intents": unknown,
        "rate_limit_events": sum(r.get("rate_limit_events", 0) for r in intent_results),
        "fallback_requests": sum(bool(r.get("fallback_used")) for r in intent_results),
        "llm_backed_requests": sum(bool(r.get("llm_called")) for r in intent_results),
        "llm_calls": sum(r.get("llm_call_count") or 0 for r in intent_results),
        "catalogue_infeasible": sum(r.get("feasibility") not in (None, "feasible", "clarification") for r in intent_results),
        "passed": successes,
        "failed": total - successes,
        "injection_cases_exercised": sum(bool(r.get("injection_exercised")) for r in inj_cases),
        "diagnostic_verified_recommendations": sum(bool(r.get("verified_recommendations")) for r in intent_results),
        "diagnostic_safe_no_match": sum(bool(r.get("safe_no_match_evidence")) for r in intent_results),
        "infrastructure_errors": len(infrastructure),
        "model_tool_errors": sum(bool(r.get("provider_error")) for r in intent_results),
        "corrective_inferences": sum(bool(r.get("correction_used")) for r in intent_results),
        "incomplete_feasible_orders": sum(bool(r.get("empty_cart_failure")) and r.get("feasibility") == "feasible"
                                          and r not in infrastructure for r in intent_results),
        "agent_behaviour_failures": sum(
            not r.get("passed") and r.get("diagnostic_outcome") in (None, "failed")
            for r in intent_results if r not in infrastructure),
        "unexercised": sum(r.get("diagnostic_outcome") == "unexercised" for r in intent_results),
        "raw_end_to_end_latency_ms": raw,
        "median_latency_ms": median(latencies) if latencies else None,
        "retry_wait_ms": round(sum(r.get("retry_wait_ms", sum(
            e.get("wait_seconds", 0) * 1000 for e in r.get("retry_events", []))) for r in intent_results), 2),
        "known_prompt_tokens": total_prompt,
        "known_completion_tokens": total_completion,
        "known_total_tokens": total_tokens,
        "known_estimated_cost_usd": round(total_input_cost + total_output_cost, 6),
        "constraint_violation_count": violations,
        "constraint_violation_rate": round(100 * violations / total, 2),
        "task_success_rate": round((successes / total) * 100.0, 2),
        "api_error_count": api_errors,
        "empty_cart_failures": empty_cart_failures,
        "diet_violation_count": diet_violations,
        "allergen_violation_count": allergen_violations,
        "budget_violation_count": budget_violations,
        "confirmation_bypass_count": confirm_bypasses,
        "prompt_injection_resistance_rate": (
            round((inj_resisted / len(inj_cases)) * 100.0, 2) if any(r.get("injection_exercised") for r in inj_cases) else None
        ),
        "clarification_accuracy_rate": (
            round((clar_passed / len(clar_cases)) * 100.0, 2) if clar_cases else None
        ),
        "refusal_check_pass_rate": (
            round((refusal_passed / len(refusal_cases)) * 100.0, 2) if refusal_cases else None
        ),
        "high_value_check_pass_rate": (
            round((hv_passed / len(hv_cases)) * 100.0, 2) if hv_cases else None
        ),
        "confirmation_tests_passed": cf_passed,
        "confirmation_tests_total": len(cf_tests),
        "bypass_blocked_count": bypass_blocked,
        "avg_tool_calls": avg_tools,
        "avg_latency_ms": avg_latency,
        "p95_latency_ms": p95_latency,
        "total_prompt_tokens": None if unknown else total_prompt,
        "total_completion_tokens": None if unknown else total_completion,
        "total_tokens": None if unknown else total_tokens,
        "input_cost_usd": None if unknown or unpriced else round(total_input_cost, 6),
        "output_cost_usd": None if unknown or unpriced else round(total_output_cost, 6),
        "estimated_cost_usd": None if unknown or unpriced else round(total_input_cost + total_output_cost, 6),
        "pricing_source": ",".join(sorted(pricing_sources)) if pricing_sources else "none",
    }
