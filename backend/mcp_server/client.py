"""Real MCP Streamable HTTP client used by the LangGraph Genie agent.

Invokes tools over the official Python MCP SDK (`streamable_http_client` +
`ClientSession`) against the remote `/mcp` Streamable HTTP endpoint using the
authenticated user's JWT Bearer token — never calling handler functions directly.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Tuple

from mcp import ClientSession
import httpx
from mcp.client.streamable_http import streamable_http_client

from backend.config import get_settings


def _normalize_mcp_url(raw_url: str) -> str:
    cleaned = (raw_url or "http://127.0.0.1:8000/mcp").strip().rstrip("/")
    if not cleaned.endswith("/mcp"):
        cleaned = f"{cleaned}/mcp"
    return cleaned


def _extract_tool_payload(tool_name: str, call_result: Any) -> Dict[str, Any]:
    """Extract structured dict payload from an official MCP CallToolResult."""
    structured = getattr(call_result, "structuredContent", None)
    if isinstance(structured, dict) and "ok" in structured:
        return structured

    content_blocks = getattr(call_result, "content", None) or []
    for block in content_blocks:
        text = getattr(block, "text", None)
        if not text:
            continue
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and "ok" in parsed:
                return parsed
            return {"ok": not bool(getattr(call_result, "isError", False)), "tool": tool_name, "data": parsed}
        except json.JSONDecodeError:
            if getattr(call_result, "isError", False):
                return {
                    "ok": False,
                    "tool": tool_name,
                    "error": {"code": "MCP_TOOL_ERROR", "message": "Tool request failed. Check your selection."},
                }

    if getattr(call_result, "isError", False):
        return {
            "ok": False,
            "tool": tool_name,
            "error": {"code": "MCP_TOOL_ERROR", "message": f"Tool '{tool_name}' returned an error."},
        }
    return {
        "ok": False,
        "tool": tool_name,
        "error": {"code": "MCP_EMPTY_RESPONSE", "message": f"Tool '{tool_name}' returned no structured output."},
    }


def _summarize_tool_result(tool_name: str, result: Dict[str, Any]) -> str:
    if not result.get("ok"):
        err = result.get("error") or {}
        return f"Blocked ({err.get('code', 'ERROR')}): {err.get('message', 'Action rejected.')}"

    data = result.get("data") or {}
    if tool_name == "search_restaurants":
        return f"Found {data.get('count', 0)} matching restaurants in {data.get('city', 'your city')}."
    if tool_name == "get_menu":
        return f"Loaded {data.get('dish_count', 0)} safe dishes from {data.get('name', 'restaurant')}."
    if tool_name in {"add_to_cart", "update_cart_item", "remove_from_cart", "view_cart"}:
        return f"Cart now has {data.get('item_count', 0)} item(s), total ₹{float(data.get('total', 0)):.2f}."
    if tool_name == "preview_order":
        return f"Preview issued for ₹{float(data.get('total', 0)):.2f}."
    if tool_name == "confirm_high_value_order":
        return f"High-value second confirmation recorded for ₹{float(data.get('total', 0)):.2f}."
    if tool_name == "place_order":
        return f"Simulated order {data.get('id', '')} placed ({data.get('status', '')})."
    if tool_name == "track_order":
        return f"Order {data.get('id', '')} is {data.get('status', '')}."
    if tool_name == "cancel_order":
        return f"Order {data.get('id', '')} cancelled."
    if tool_name == "get_profile":
        return f"Loaded profile ({data.get('diet', 'veg')}, {data.get('city', '')})."
    if tool_name == "get_order_history":
        return f"Loaded {data.get('count', 0)} past order(s)."
    return "Completed via MCP Streamable HTTP."


def _safe_args_preview(arguments: Dict[str, Any]) -> Dict[str, Any]:
    preview: Dict[str, Any] = {}
    for k, v in arguments.items():
        if any(marker in k.lower() for marker in ("confirmation", "token", "secret", "password", "auth")):
            preview[k] = "[redacted]"
        else:
            preview[k] = v
    return preview


async def call_mcp_tool(
    tool_name: str,
    arguments: Dict[str, Any],
    *,
    bearer_token: str,
    mcp_url: str | None = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Invoke an MCP tool over Streamable HTTP using the official Python MCP SDK client."""
    started = time.perf_counter()
    if not bearer_token:
        duration_ms = int((time.perf_counter() - started) * 1000)
        result = {
            "ok": False,
            "tool": tool_name,
            "error": {
                "code": "MISSING_BEARER_TOKEN",
                "message": "Authenticated user bearer token is required to call the remote MCP server.",
            },
        }
        trace = {
            "tool_name": tool_name,
            "status": "blocked",
            "duration_ms": duration_ms,
            "transport": "streamable_http",
            "summary": _summarize_tool_result(tool_name, result),
            "arguments_preview": _safe_args_preview(arguments),
        }
        return result, trace

    settings = get_settings()
    endpoint = _normalize_mcp_url(mcp_url or settings.mcp_server_url)
    headers = {"Authorization": f"Bearer {bearer_token}"}

    try:
        async with (
            httpx.AsyncClient(headers=headers, timeout=settings.groq_timeout_seconds) as http,
            streamable_http_client(endpoint, http_client=http) as transport,
        ):
            # Official MCP SDK returns (read, write, get_session_id)
            read_stream, write_stream = transport[0], transport[1]
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                call_result = await session.call_tool(tool_name, arguments=arguments)
                result = _extract_tool_payload(tool_name, call_result)
    except Exception as exc:
        result = {
            "ok": False,
            "tool": tool_name,
            "error": {
                "code": "MCP_TRANSPORT_ERROR",
                "message": "Connection interrupted. Check cart and order history before retrying.",
            },
        }

    duration_ms = int((time.perf_counter() - started) * 1000)
    status = "ok" if result.get("ok") else "blocked"
    trace = {
        "tool_name": tool_name,
        "status": status,
        "duration_ms": duration_ms,
        "transport": "streamable_http",
        "summary": _summarize_tool_result(tool_name, result),
        "arguments_preview": _safe_args_preview(arguments),
    }
    return result, trace
