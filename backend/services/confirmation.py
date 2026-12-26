"""Secure order confirmation lifecycle service.

Each confirmation ID is:
- Cryptographically random (`secrets.token_urlsafe(24)`)
- Bound to `user_id`
- Bound to exact cart snapshot SHA-256 fingerprint (items + qty + unit_price + cart_version + total)
- Time-limited with MongoDB TTL (`expires_at`)
- Invalidated whenever the cart is mutated (version mismatch / explicit invalidation)
- Single-use via atomic `find_one_and_update` (and MongoDB transaction when supported)
- Enforces a strict, server-recorded second confirmation stage for orders strictly above ₹2,000:
  callers CANNOT bypass this with `high_value_confirmed=true`. A valid server-issued
  `high_value_confirmation_token` recorded via `grant_high_value_confirmation()` is mandatory.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from backend.config import get_settings
from backend.services.guardrails import GuardrailViolationError, requires_second_confirmation


def compute_cart_fingerprint(
    user_id: str,
    restaurant_id: str,
    cart_version: int,
    items: List[Dict[str, Any]],
    total: float,
) -> str:
    """Compute SHA-256 hash over user, restaurant, cart version, items, and total."""
    canonical_items = sorted(
        [
            {
                "dish_id": str(it["dish_id"]),
                "quantity": int(it["quantity"]),
                "unit_price": round(float(it["unit_price"]), 2),
            }
            for it in items
        ],
        key=lambda x: x["dish_id"],
    )
    payload = {
        "user_id": user_id,
        "restaurant_id": restaurant_id,
        "cart_version": int(cart_version),
        "total": round(float(total), 2),
        "items": canonical_items,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _as_utc(dt: Any) -> datetime:
    if isinstance(dt, datetime):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    if isinstance(dt, str):
        parsed = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def invalidate_user_confirmations(
    db: AsyncDatabase,
    user_id: str,
    *,
    session: Any = None,
) -> None:
    """Invalidate all unused confirmations for a user after any cart mutation."""
    await db.confirmations.update_many(
        {"user_id": user_id, "invalidated": False, "used": False},
        {"$set": {"invalidated": True, "invalidated_at": datetime.now(timezone.utc)}},
        session=session,
    )


async def issue_confirmation(
    db: AsyncDatabase,
    user_id: str,
    restaurant_id: str,
    cart_version: int,
    items: List[Dict[str, Any]],
    subtotal: float,
    delivery_fee: float,
    taxes: float,
    total: float,
    budget_limit: Optional[float] = None,
) -> Dict[str, Any]:
    """Create a fresh cryptographically bound confirmation record after invalidating old ones."""
    settings = get_settings()
    await invalidate_user_confirmations(db, user_id)

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)
    confirmation_id = f"cfm_{secrets.token_urlsafe(24)}"
    fingerprint = compute_cart_fingerprint(user_id, restaurant_id, cart_version, items, total)
    needs_high_value = requires_second_confirmation(total, settings.high_value_threshold_inr)

    doc = {
        "confirmation_id": confirmation_id,
        "user_id": user_id,
        "restaurant_id": restaurant_id,
        "cart_version": int(cart_version),
        "cart_fingerprint": fingerprint,
        "items": [
            {
                "dish_id": str(it["dish_id"]),
                "quantity": int(it["quantity"]),
                "unit_price": round(float(it["unit_price"]), 2),
            }
            for it in items
        ],
        "subtotal": round(float(subtotal), 2),
        "delivery_fee": round(float(delivery_fee), 2),
        "taxes": round(float(taxes), 2),
        "total": round(float(total), 2),
        "budget_limit": round(float(budget_limit), 2) if budget_limit is not None else None,
        "requires_high_value_confirm": needs_high_value,
        "high_value_confirmed": False,
        "high_value_token_hash": None,
        "high_value_confirmed_at": None,
        "used": False,
        "invalidated": False,
        "created_at": now,
        "expires_at": expires_at,
    }
    await db.confirmations.insert_one(doc)
    return doc


async def grant_high_value_confirmation(
    db: AsyncDatabase,
    user_id: str,
    confirmation_id: str,
    acknowledge_amount_inr: float,
) -> Dict[str, Any]:
    """Complete the mandatory second confirmation stage for orders above ₹2,000.

    Returns a record containing the plaintext `high_value_confirmation_token` once
    (only its SHA-256 hash is stored in MongoDB).
    """
    now = datetime.now(timezone.utc)
    record = await db.confirmations.find_one({"confirmation_id": confirmation_id})
    if not record:
        raise GuardrailViolationError("CONFIRMATION_NOT_FOUND", "Confirmation ID was not found.")
    if record["user_id"] != user_id:
        raise GuardrailViolationError("FORBIDDEN_CROSS_USER_ACCESS", "Confirmation ID belongs to another user.")
    if record.get("invalidated"):
        raise GuardrailViolationError("CONFIRMATION_INVALIDATED", "Cart changed after preview. Please preview again.")
    if record.get("used"):
        raise GuardrailViolationError("CONFIRMATION_ALREADY_USED", "This confirmation ID has already been used.")
    if not record.get("requires_high_value_confirm"):
        raise GuardrailViolationError(
            "HIGH_VALUE_NOT_REQUIRED",
            "This order does not exceed the ₹2,000 high-value threshold.",
        )

    if _as_utc(record["expires_at"]) <= now:
        raise GuardrailViolationError("CONFIRMATION_EXPIRED", "Confirmation ID has expired. Please preview again.")

    expected_total = round(float(record["total"]), 2)
    if round(float(acknowledge_amount_inr), 2) != expected_total:
        raise GuardrailViolationError(
            "AMOUNT_MISMATCH",
            f"Acknowledged amount ₹{acknowledge_amount_inr:.2f} does not match order total ₹{expected_total:.2f}.",
        )

    hv_token = f"hvc_{secrets.token_urlsafe(24)}"
    hv_token_hash = _hash_token(hv_token)
    updated = await db.confirmations.find_one_and_update(
        {
            "confirmation_id": confirmation_id,
            "user_id": user_id,
            "used": False,
            "invalidated": False,
            "requires_high_value_confirm": True,
            "expires_at": {"$gt": now},
        },
        {
            "$set": {
                "high_value_confirmed": True,
                "high_value_token_hash": hv_token_hash,
                "high_value_confirmed_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise GuardrailViolationError("CONFIRMATION_INVALID", "Unable to record high-value confirmation.")

    return {
        **updated,
        "high_value_confirmation_token": hv_token,
    }


def validate_high_value_approval(
    record: Dict[str, Any],
    high_value_confirmation_token: Optional[str],
) -> None:
    """Strictly validate server-recorded second-stage approval for orders > ₹2,000.

    Boolean flags like `high_value_confirmed=true` are NEVER accepted as proof.
    """
    if not record.get("requires_high_value_confirm"):
        return

    stored_hash = record.get("high_value_token_hash")
    if not record.get("high_value_confirmed") or not stored_hash or not record.get("high_value_confirmed_at"):
        raise GuardrailViolationError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            (
                f"Order total ₹{float(record.get('total', 0)):.2f} exceeds ₹2,000. "
                "A server-recorded second-stage confirmation is required before placing this order."
            ),
            {"total": round(float(record.get("total", 0)), 2), "threshold": 2000.0},
        )

    if not high_value_confirmation_token or not isinstance(high_value_confirmation_token, str):
        raise GuardrailViolationError(
            "HIGH_VALUE_TOKEN_REQUIRED",
            "A valid high_value_confirmation_token from the second-stage confirmation step is required.",
            {"total": round(float(record.get("total", 0)), 2), "threshold": 2000.0},
        )

    provided_hash = _hash_token(high_value_confirmation_token.strip())
    if not secrets.compare_digest(provided_hash, str(stored_hash)):
        raise GuardrailViolationError(
            "HIGH_VALUE_TOKEN_INVALID",
            "Invalid high_value_confirmation_token. Second-stage confirmation rejected.",
        )

    # Confirm second approval happened after initial preview creation
    if _as_utc(record["high_value_confirmed_at"]) < _as_utc(record["created_at"]):
        raise GuardrailViolationError(
            "HIGH_VALUE_CONFIRMATION_INVALID",
            "High-value confirmation timestamp is invalid.",
        )


async def verify_and_consume_confirmation(
    db: AsyncDatabase,
    user_id: str,
    confirmation_id: str,
    current_restaurant_id: str,
    current_cart_version: int,
    current_items: List[Dict[str, Any]],
    current_total: float,
    high_value_confirmation_token: Optional[str] = None,
    *,
    session: Any = None,
) -> Dict[str, Any]:
    """Validate and atomically mark a confirmation ID as used (single-use guarantee)."""
    now = datetime.now(timezone.utc)
    existing = await db.confirmations.find_one(
        {"confirmation_id": confirmation_id},
        session=session,
    )
    if not existing:
        raise GuardrailViolationError(
            "CONFIRMATION_NOT_FOUND",
            "Confirmation ID not found. Call preview_order first.",
        )
    if existing["user_id"] != user_id:
        raise GuardrailViolationError(
            "FORBIDDEN_CROSS_USER_ACCESS",
            "This confirmation ID does not belong to the authenticated user.",
        )
    if existing.get("used"):
        raise GuardrailViolationError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation ID has already been consumed to prevent duplicate orders.",
        )
    if existing.get("invalidated"):
        raise GuardrailViolationError(
            "CONFIRMATION_INVALIDATED",
            "Your cart changed after preview. Please run preview_order again.",
        )

    if _as_utc(existing["expires_at"]) <= now:
        raise GuardrailViolationError(
            "CONFIRMATION_EXPIRED",
            "Confirmation ID expired. Please run preview_order again.",
        )

    expected_fp = compute_cart_fingerprint(
        user_id, current_restaurant_id, current_cart_version, current_items, current_total
    )
    if existing.get("cart_fingerprint") != expected_fp:
        raise GuardrailViolationError(
            "CART_MODIFIED",
            "Cart contents or totals changed since preview. Please preview your order again.",
        )

    stored_budget = existing.get("budget_limit")
    if stored_budget is not None and round(float(current_total), 2) > round(float(stored_budget), 2):
        raise GuardrailViolationError(
            "BUDGET_EXCEEDED",
            f"Order total ₹{float(current_total):.2f} exceeds the active budget limit of ₹{float(stored_budget):.2f}.",
            {"total": round(float(current_total), 2), "budget_limit": round(float(stored_budget), 2)},
        )

    # Strictly enforce server-recorded second-stage confirmation token above ₹2,000
    validate_high_value_approval(existing, high_value_confirmation_token)

    query: Dict[str, Any] = {
        "confirmation_id": confirmation_id,
        "user_id": user_id,
        "used": False,
        "invalidated": False,
        "cart_fingerprint": expected_fp,
        "expires_at": {"$gt": now},
    }
    if existing.get("requires_high_value_confirm"):
        query["high_value_confirmed"] = True
        query["high_value_token_hash"] = existing["high_value_token_hash"]

    consumed = await db.confirmations.find_one_and_update(
        query,
        {
            "$set": {
                "used": True,
                "used_at": now,
                "high_value_verified": bool(existing.get("requires_high_value_confirm")),
            }
        },
        return_document=ReturnDocument.AFTER,
        session=session,
    )
    if not consumed:
        raise GuardrailViolationError(
            "CONFIRMATION_RACE_CONFLICT",
            "Order confirmation was already used or invalidated concurrently.",
        )
    return consumed


async def release_confirmation_claim(
    db: AsyncDatabase,
    confirmation_id: str,
    user_id: str,
) -> None:
    """Compensate a claimed confirmation when a non-transactional checkout aborts."""
    await db.confirmations.update_one(
        {"confirmation_id": confirmation_id, "user_id": user_id, "used": True},
        {"$set": {"used": False}, "$unset": {"used_at": ""}},
    )
