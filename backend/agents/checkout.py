"""Confirmation decisions use the authenticated conversation, never model arguments."""
import re
import secrets
from datetime import datetime, timezone

from backend.services.commerce import _revalidate_cart_for_checkout
from backend.services.confirmation import (
    _as_utc, compute_cart_fingerprint, grant_high_value_confirmation, validate_high_value_approval,
)
from backend.services.guardrails import GuardrailViolationError

_SECRET = re.compile(
    r"(?:cfm|hvc)_[\w-]+|(?:gsk_|sk-)[\w-]+|bearer\s+[\w.~-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+"
    r"|(?:password|api[_ -]?key|access_token)\s*[:=]\s*\S+", re.I)


def public_chat(value):
    """Keep the REST/MCP contract separate from chat cards, model context and SSE."""
    if isinstance(value, dict):
        return {k: public_chat(v) for k, v in value.items()
                if k.lower() not in {"password", "authorization", "api_key", "bearer_token", "access_token", "confirmation_id", "pending_confirmation_id", "high_value_confirmation_token"}}
    if isinstance(value, list):
        return [public_chat(v) for v in value]
    if isinstance(value, str):
        return _SECRET.sub("[private]", value)
    return value


def card(preview):
    if not isinstance(preview, dict) or not preview.get("confirmation_id"):
        return {"status": "Invalidated"}
    return {**preview, "preview_ref": secrets.token_hex(16), "status": "Awaiting confirmation"}


def last_preview(messages):
    for message in reversed(messages):
        if message.get("role") == "assistant" and message.get("preview") is not None:
            preview = message["preview"]
            return preview if isinstance(preview, dict) else None
    return None


def status_for(record, pending, preview):
    if record and record.get("used"):
        return "Order placed"
    if record and record.get("cancelled_by_user"):
        return "Cancelled"
    try:
        if _as_utc(preview.get("expires_at")) <= datetime.now(timezone.utc):
            return "Expired"
        if not record or record.get("invalidated") or not pending or pending != preview.get("confirmation_id"):
            return "Invalidated"
        if _as_utc(record.get("expires_at")) <= datetime.now(timezone.utc):
            return "Expired"
    except (ValueError, OverflowError):
        return "Invalidated"
    return "Awaiting confirmation"


async def decide(db, state):
    """Choose at most one action. Renewing a preview always ends this turn."""
    user = state["user"]
    pending = state.get("prior_pending_confirmation_id")
    shown = last_preview(state.get("history_messages", []))
    ref = state.get("preview_ref")
    supplied = state.get("explicit_confirmation_id")
    intent = state["intent"]
    if ((ref and (not shown or shown.get("preview_ref") != ref)) or
            (supplied and supplied != pending)):
        return None, "That preview is no longer current. Please review your latest cart."
    if intent in {"reject", "revise"}:
        cancelled = intent == "reject"
        if pending:
            await db.confirmations.update_one(
                {"user_id": user["id"], "confirmation_id": pending, "used": False},
                {"$set": {"invalidated": True, "cancelled_by_user": cancelled}})
            await db.conversations.update_one(
                {"user_id": user["id"], "id": state["conversation_id"], "pending_confirmation_id": pending},
                {"$set": {"pending_confirmation_id": None}})
        state["confirmation_status"] = "Cancelled" if cancelled else "Invalidated"
        if not cancelled:
            return None, "I haven’t placed the order. What would you like to change before I preview it again?"
        return None, "Cancelled. Your cart is unchanged."
    if intent == "preview" or not pending or not shown or shown.get("confirmation_id") != pending:
        return "preview_order", "Please review the current total and confirm to place the order."

    record = await db.confirmations.find_one({"user_id": user["id"], "confirmation_id": pending})
    status = status_for(record, pending, shown)
    if status == "Order placed":
        state["confirmation_status"] = "Order placed"
        return None, "This order has already been placed. Check your order history."
    if status != "Awaiting confirmation":
        return "preview_order", f"Your previous preview is {status.lower()}. Review the new total and confirm again."

    cart = await _revalidate_cart_for_checkout(db, user)
    fingerprint = compute_cart_fingerprint(user["id"], cart["restaurant_id"], cart["version"],
                                           cart["items"], cart["total"])
    if record["cart_fingerprint"] != fingerprint or shown["total"] != cart["total"]:
        return "preview_order", "Your cart or total changed. Please review and confirm again."

    if record.get("requires_high_value_confirm"):
        amount = state.get("acknowledged_total")
        if ref and amount is not None and state.get("trusted_ui_action") == "confirm_preview":
            approval = await grant_high_value_confirmation(db, user["id"], pending, amount)
            state["high_value_confirmation_token"] = approval["high_value_confirmation_token"]
        else:
            validate_high_value_approval(record, state.get("high_value_confirmation_token"))
    return "place_order", ""


def make_checkout_node(db, execute):
    async def checkout(state):
        turn = dict(state)
        try:
            action, reply = await decide(db, turn)
        except GuardrailViolationError as exc:
            if exc.code.startswith("HIGH_VALUE") or exc.code == "AMOUNT_MISMATCH":
                return {"assistant_reply": "Please review the total and give separate high-value approval on the preview card."}
            return {"assistant_reply": exc.message, "safety_notices": [exc.message]}
        if not action:
            return {"assistant_reply": reply, "confirmation_status": turn.get("confirmation_status")}
        # No planner, retry loop or same-turn preview-to-placement transition.
        turn["pending_tool_calls"] = [{"id": "checkout", "name": action, "arguments": {}}]
        result = await execute(turn)
        if result.get("active_order"):
            result["confirmation_status"] = "Order placed"
            reply = f'Order **{result["active_order"]["id"]}** placed successfully.'
        elif not result.get("order_preview"):
            notices = result.get("safety_notices", [])
            reply = notices[-1].partition(": ")[-1] if notices else "Check your cart and order history before trying again."
            result["safety_notices"] = []
        result["assistant_reply"] = reply
        return result
    return checkout
