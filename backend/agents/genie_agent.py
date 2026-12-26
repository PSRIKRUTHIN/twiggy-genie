"""High-level runner for the Twiggy Genie agent with SSE streaming support."""

from __future__ import annotations

import asyncio
import logging
import json
import time
from typing import Any, AsyncGenerator, Dict, Optional

from pymongo.asynchronous.database import AsyncDatabase

from backend.agents.usage import summary
from backend.agents.graph import build_genie_graph
from backend.agents.checkout import public_chat
from backend.agents.memory import append_conversation_turn, get_or_create_conversation
from backend.config import get_settings


def _sse_event(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def run_genie_turn(
    db: AsyncDatabase,
    user: Dict[str, Any],
    message: str,
    *,
    bearer_token: str = "",
    conversation_id: Optional[str] = None,
    explicit_confirmation_id: Optional[str] = None,
    preview_ref: Optional[str] = None,
    acknowledged_total: Optional[float] = None,
    trusted_ui_action: Optional[str] = None,
    high_value_confirmation_token: Optional[str] = None,
    budget_override: Optional[float] = None,
) -> Dict[str, Any]:
    """Execute one full LangGraph turn via remote MCP Streamable HTTP and persist safe state."""
    settings = get_settings()
    started = time.perf_counter()
    conv = await get_or_create_conversation(
        db, user_id=user["id"], conversation_id=conversation_id, first_message=message
    )

    prior_pending_conf_id = conv.get("pending_confirmation_id")
    prior_active_budget = (await db.carts.find_one({"user_id": user["id"]}) or {}).get("active_budget_limit")
    graph = build_genie_graph(db)
    initial_state = {
        "user_id": user["id"],
        "user": user,
        "bearer_token": bearer_token,
        "conversation_id": conv["id"],
        "user_message": message,
        "explicit_confirmation_id": explicit_confirmation_id,
        "preview_ref": preview_ref,
        "acknowledged_total": acknowledged_total,
        "trusted_ui_action": trusted_ui_action,
        "high_value_confirmation_token": high_value_confirmation_token,
        "budget_override": budget_override,
        "displayed": conv.get("displayed", {}),
        "history_messages": conv.get("messages", []),
        "last_restaurant_id": conv.get("last_restaurant_id"),
        "last_dish_ids": conv.get("last_dish_ids", []),
        "last_order_id": conv.get("last_order_id"),
        "pending_confirmation_id": prior_pending_conf_id,
        "prior_pending_confirmation_id": prior_pending_conf_id,
        "active_budget_limit": prior_active_budget,
        "streamed_reply_tokens": False,
        "max_tool_loops": settings.max_agent_tool_loops,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }

    final_state = await asyncio.wait_for(graph.ainvoke(initial_state, config={"recursion_limit": 12 + 3 * settings.max_agent_tool_loops}), timeout=90)
    if final_state.get("error_message") and final_state.get("tool_trace"):
        from backend.services.commerce import build_cart_response
        final_state["current_cart"] = await build_cart_response(db, user)
    latency_ms = int((time.perf_counter() - started) * 1000)

    reply = final_state.get("assistant_reply", "")
    trace = final_state.get("tool_trace", [])
    preview = final_state.get("order_preview")
    active_order = final_state.get("active_order")

    final_pending_conf_id = final_state.get("pending_confirmation_id")
    final_active_budget = final_state.get("active_budget_limit")
    cart_now = final_state.get("current_cart") or {}
    cart_is_empty = not cart_now.get("items")

    # Never pass bearer_token or high_value_confirmation_token to persistence
    await append_conversation_turn(
        db=db,
        user_id=user["id"],
        conversation_id=conv["id"],
        user_message=message,
        assistant_reply=reply,
        tool_trace=trace,
        displayed=final_state.get("displayed"),
        last_restaurant_id=final_state.get("last_restaurant_id"),
        last_dish_ids=final_state.get("last_dish_ids"),
        last_order_id=final_state.get("last_order_id"),
        pending_confirmation_id=final_pending_conf_id if preview else None,
        # Cart mutations, rejection and placement clear their own pending records.
        clear_pending_confirmation=False,
        active_budget_limit=final_active_budget,
        clear_active_budget=(final_active_budget is None and (active_order is not None or cart_is_empty)),
        preview=preview,
        order=active_order,
    )

    return public_chat({
        "conversation_id": conv["id"],
        "reply": reply,
        "confirmation_status": final_state.get("confirmation_status"),
        "tool_trace": trace,
        "restaurants": final_state.get("restaurants_found", []),
        "cart": final_state.get("current_cart"),
        "preview": preview,
        "order": active_order,
        "safety_notices": final_state.get("safety_notices", []),
        "weather_context": final_state.get("weather_context"),
        "streamed_reply_tokens": bool(final_state.get("streamed_reply_tokens", False)),
        "latency_ms": latency_ms,
        "usage": summary(final_state),
        "error": final_state.get("error_message"),
        "inference_status": final_state.get("inference_status"),
        "retry_after": final_state.get("retry_after"),
    })


async def stream_genie_turn(
    db: AsyncDatabase,
    user: Dict[str, Any],
    message: str,
    *,
    bearer_token: str = "",
    conversation_id: Optional[str] = None,
    explicit_confirmation_id: Optional[str] = None,
    preview_ref: Optional[str] = None,
    acknowledged_total: Optional[float] = None,
    trusted_ui_action: Optional[str] = None,
    high_value_confirmation_token: Optional[str] = None,
    budget_override: Optional[float] = None,
) -> AsyncGenerator[str, None]:
    """Stream real-time LangGraph progress, tool traces, cards, and genuine Groq tokens via SSE."""
    from backend.agents.nodes import live_event_queue

    yield _sse_event("status", {"stage": "thinking", "label": "Understanding request & safety profile"})

    queue: asyncio.Queue = asyncio.Queue()
    sentinel = object()

    async def _runner() -> Dict[str, Any]:
        token = live_event_queue.set(queue)
        try:
            return await run_genie_turn(
                db=db,
                user=user,
                message=message,
                bearer_token=bearer_token,
                conversation_id=conversation_id,
                explicit_confirmation_id=explicit_confirmation_id,
                preview_ref=preview_ref,
                acknowledged_total=acknowledged_total,
                trusted_ui_action=trusted_ui_action,
                high_value_confirmation_token=high_value_confirmation_token,
                budget_override=budget_override,
            )
        finally:
            live_event_queue.reset(token)
            await queue.put((sentinel, None))

    task = asyncio.create_task(_runner())

    try:
        while True:
            event_name, payload = await queue.get()
            if event_name is sentinel:
                break
            yield _sse_event(str(event_name), payload)
        result = await task
    except Exception as exc:
        logging.getLogger(__name__).warning("Chat interrupted (%s)", type(exc).__name__)
        yield _sse_event("error", {"message": "Request interrupted. Check your cart and orders before retrying."})
        return

    finally:
        if not task.done():
            task.cancel()

    reply = result.get("reply", "")
    if result.get("restaurants"):
        yield _sse_event("restaurants", {"restaurants": result["restaurants"]})
    # Tool events stream immediately. Release only the checked final reply, never an intermediate proposal.
    if reply and not result.get("streamed_reply_tokens"):
        yield _sse_event("token", {"text": reply})

    yield _sse_event(
        "done",
        {
            "conversation_id": result["conversation_id"],
            "reply": reply,
            "confirmation_status": result.get("confirmation_status"),
            "safety_notices": result.get("safety_notices", []),
            "weather_context": result.get("weather_context"),
            "latency_ms": result["latency_ms"],
            "usage": result["usage"],
        },
    )
