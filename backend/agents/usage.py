"""Turn-level accounting. A missing provider counter is not a measured zero."""
from time import perf_counter

from backend.services.pricing import estimate_groq_cost_usd


def counters(response):
    def field(obj, key):
        return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)

    for usage in (field(response, "usage"), field(field(response, "x_groq"), "usage")):
        values = tuple(field(usage, k) for k in ("prompt_tokens", "completion_tokens"))
        if all(type(n) is int and n >= 0 for n in values) and sum(values):
            return values
    return None


def record(state, started, model, counts=None, failed=False, attempts=1):
    result = {
        "model_used": model,
        "llm_call_count": state.get("llm_call_count", 0) + attempts,
        "inference_latency_ms": state.get("inference_latency_ms", 0) + (perf_counter() - started) * 1000,
        "usage_unknown": state.get("usage_unknown", False) or counts is None,
        "inference_failed": failed,
    }
    if counts or state.get("total_tokens"):
        p, c = counts or (0, 0)
        result["prompt_tokens"] = state.get("prompt_tokens", 0) + p
        result["completion_tokens"] = state.get("completion_tokens", 0) + c
        result["total_tokens"] = result["prompt_tokens"] + result["completion_tokens"]
    return result


def intent_label(state):
    purpose = (state.get("selection") or {}).get("purpose")
    if purpose:
        return {"browse": "SEARCH", "recommend": "RECOMMEND", "meal": "MEAL_FULFILMENT",
                "dish": "ADD_TO_CART", "ambiguous": "CLARIFICATION"}.get(purpose, "SEARCH")
    return {"cart": "MODIFY_CART", "quantity": "MODIFY_CART", "checkout": "PREVIEW_ORDER",
            "preview": "PREVIEW_ORDER", "confirm": "CONFIRM_ORDER", "reject": "REJECT_PREVIEW",
            "track": "TRACK_ORDER", "cancel": "CANCEL_ORDER", "clarify": "CLARIFICATION"}.get(
                state.get("intent"), "SEARCH")


def summary(state):
    calls = state.get("llm_call_count", 0)
    mode = "fallback" if state.get("inference_failed") else "llm" if calls else "deterministic"
    unknown = state.get("usage_unknown", False)
    trace = state.get("tool_trace", [])
    cost = None
    if not unknown:
        try:
            cost = estimate_groq_cost_usd(state.get("prompt_tokens", 0), state.get("completion_tokens", 0),
                                          model=state["model_used"])["total_cost_usd"] if calls else 0.0
        except ValueError:
            pass
    return {
        "intent": "VIEW_CART" if state.get("direct_cart") else intent_label(state),
        "provider_error": state.get("provider_error"), "correction_used": state.get("correction_used", False),
        "fallback_used": mode == "fallback", "fallback_reason": state.get("fallback_reason"),
        "estimated_cost_usd": cost, "rate_limit_events": state.get("rate_limit_events", 0),
        "mcp_duration_ms": sum(t.get("duration_ms", 0) for t in trace),
        "mcp_tool_calls": [{"name": t["tool_name"], "status": t.get("status"), "duration_ms": t.get("duration_ms")}
                           for t in trace],
        "execution_mode": mode, "llm_called": bool(calls), "llm_call_count": calls,
        "model": state.get("model_used") if calls else None,
        "model_used": state.get("model_used") if calls else None,
        "inference_latency_ms": round(state.get("inference_latency_ms", 0), 2),
        "retry_wait_ms": round(state.get("retry_wait_ms", 0), 2),
        **{"known_" + k: state.get(k, 0) for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
        "usage_status": "unknown" if unknown else "reported" if calls else "not_called",
        **{k: None if unknown else state.get(k, 0) for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
    }
