"""Validate the provider-facing contract before translating to MCP."""
import json
import math
import re

from jsonschema import Draft202012Validator

from backend.agents.prompts import GROQ_MCP_TOOLS

SCHEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in GROQ_MCP_TOOLS}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated argument")
    return obj


def arguments(call):
    schema = SCHEMAS[call["name"]]
    if not isinstance(call.get("arguments"), str) or len(call["arguments"]) > 8192:
        raise ValueError("Malformed arguments")
    args = json.loads(call["arguments"], object_pairs_hook=unique)
    if not isinstance(args, dict):
        raise ValueError("Expected object")
    for key, value in list(args.items()):
        kind = schema["properties"][key]["type"]
        if value is None and key not in schema.get("required", []):
            del args[key]
        elif kind == "integer" and isinstance(value, str) and re.fullmatch(r"[0-9]{1,6}", value):
            args[key] = int(value)
        elif kind == "number" and isinstance(value, str) and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]+)?", value):
            args[key] = float(value)
        elif kind == "boolean" and isinstance(value, str) and value.lower() in {"true", "false"}:
            args[key] = value.lower() == "true"
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("Nonfinite argument")
            if kind == "integer" and value.is_integer():
                args[key] = int(value)
    if not Draft202012Validator(schema).is_valid(args):
        raise ValueError("Invalid tool arguments")
    return args


def diagnostic(exc):
    # Provider messages can contain the entire completion and private context.
    body = getattr(exc, "body", None)
    body = body if isinstance(body, dict) else {}
    error = body.get("error", body)
    code = error.get("code") if isinstance(error, dict) else None
    descriptions = {
        "tool_use_failed": "Provider could not generate a valid tool call.",
        "invalid_tool_arguments": "Provider rejected generated tool arguments.",
        "invalid_request_error": "Provider rejected the request format.",
        "model_not_found": "Configured model unavailable.",
        "rate_limit_exceeded": "Provider request limit reached.",
        "context_length_exceeded": "Request exceeds model context.",
    }
    if not isinstance(code, str) or code not in descriptions:
        code = "provider_error"
    return {"code": code, "description": descriptions.get(code, "Inference request failed.")}
