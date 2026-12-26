"""Shared inference price estimates, USD per million tokens."""
import os
from typing import Any, Dict, Optional, Tuple

# Published Groq USD pricing per 1M tokens: (input_per_1m, output_per_1m).
# Override anytime via GROQ_INPUT_COST_PER_1M and GROQ_OUTPUT_COST_PER_1M env vars.
GROQ_MODEL_PRICING: Dict[str, Tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.33, 0.71),  # https://console.groq.com/docs/model/openai/gpt-oss-120b
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "meta-llama/llama-4-scout-17b-16e-instruct": (0.11, 0.34),
    "meta-llama/llama-4-maverick-17b-128e-instruct": (0.20, 0.60),
    "mixtral-8x7b-32768": (0.24, 0.24),
    "gemma2-9b-it": (0.20, 0.20),
}


def resolve_groq_pricing(
    model: str,
    input_rate_override: Optional[float] = None,
    output_rate_override: Optional[float] = None,
) -> Tuple[float, float, str]:
    """Resolve (input_cost_per_1m, output_cost_per_1m, source) for a Groq model."""
    env_in = os.getenv("GROQ_INPUT_COST_PER_1M")
    env_out = os.getenv("GROQ_OUTPUT_COST_PER_1M")

    if input_rate_override is not None and output_rate_override is not None:
        return float(input_rate_override), float(output_rate_override), "arg_override"

    if env_in and env_out:
        try:
            in_val, out_val = float(env_in), float(env_out)
            if in_val >= 0 and out_val >= 0:
                return in_val, out_val, "env_override"
        except ValueError:
            pass

    model_key = (model or "").strip().lower()
    if model_key in GROQ_MODEL_PRICING:
        in_r, out_r = GROQ_MODEL_PRICING[model_key]
        return in_r, out_r, f"table:{model_key}"

    raise ValueError("Unknown Groq pricing. Supply both per-million token rates.")


def estimate_groq_cost_usd(
    prompt_tokens: int,
    completion_tokens: int,
    model: str = "openai/gpt-oss-120b",
    *,
    input_rate_override: Optional[float] = None,
    output_rate_override: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute exact estimated Groq API cost from separate input and output token usage."""
    in_rate, out_rate, source = resolve_groq_pricing(
        model,
        input_rate_override=input_rate_override,
        output_rate_override=output_rate_override,
    )
    p_tok = max(0, int(prompt_tokens or 0))
    c_tok = max(0, int(completion_tokens or 0))
    input_cost = (p_tok / 1_000_000.0) * in_rate
    output_cost = (c_tok / 1_000_000.0) * out_rate
    return {
        "input_cost_usd": round(input_cost, 6),
        "output_cost_usd": round(output_cost, 6),
        "total_cost_usd": round(input_cost + output_cost, 6),
        "input_rate_per_1m": in_rate,
        "output_rate_per_1m": out_rate,
        "pricing_source": source,
    }


