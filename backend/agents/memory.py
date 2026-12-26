"""Persistent MongoDB conversation memory and multi-turn reference tracking."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo.asynchronous.database import AsyncDatabase

from backend.agents.checkout import public_chat, status_for


async def get_or_create_conversation(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: Optional[str] = None,
    first_message: str = "New chat",
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    if conversation_id:
        existing = await db.conversations.find_one({"id": conversation_id, "user_id": user_id})
        if existing:
            return existing

    new_id = f"conv_{secrets.token_hex(6)}"
    doc = {
        "id": new_id,
        "user_id": user_id,
        "title": (first_message.strip()[:120] or "New order chat"),
        "messages": [],
        "last_restaurant_id": None,
        "last_dish_ids": [],
        "last_order_id": None,
        "pending_confirmation_id": None,
        "active_budget_limit": None,
        "created_at": now,
        "updated_at": now,
    }
    await db.conversations.insert_one(doc)
    return doc


async def append_conversation_turn(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: str,
    user_message: str,
    assistant_reply: str,
    tool_trace: List[Dict[str, Any]],
    *,
    displayed: Optional[Dict[str, Any]] = None,
    last_restaurant_id: Optional[str] = None,
    last_dish_ids: Optional[List[str]] = None,
    last_order_id: Optional[str] = None,
    pending_confirmation_id: Optional[str] = None,
    clear_pending_confirmation: bool = False,
    active_budget_limit: Optional[float] = None,
    clear_active_budget: bool = False,
    preview: Optional[Dict[str, Any]] = None,
    order: Optional[Dict[str, Any]] = None,
) -> None:
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    turns = [
        {"role": "user", "content": user_message, "timestamp": now_iso, "tool_trace": []},
        {
            "role": "assistant",
            "content": assistant_reply,
            "timestamp": now_iso,
            "tool_trace": tool_trace,
            "preview": preview,
            "order": order,
        },
    ]
    updates: Dict[str, Any] = {"updated_at": now, "displayed": displayed or {}}
    if last_restaurant_id is not None:
        updates["last_restaurant_id"] = last_restaurant_id
    if last_dish_ids is not None:
        updates["last_dish_ids"] = last_dish_ids
    if last_order_id is not None:
        updates["last_order_id"] = last_order_id
    if clear_pending_confirmation:
        updates["pending_confirmation_id"] = None
    elif pending_confirmation_id is not None:
        updates["pending_confirmation_id"] = pending_confirmation_id
    if clear_active_budget:
        updates["active_budget_limit"] = None
    elif active_budget_limit is not None:
        updates["active_budget_limit"] = float(active_budget_limit)

    await db.conversations.update_one(
        {"id": conversation_id, "user_id": user_id},
        {"$push": {"messages": {"$each": turns}}, "$set": updates},
    )


async def clear_user_pending_confirmations(
    db: AsyncDatabase,
    user_id: str,
    *,
    session: Any = None,
) -> None:
    """Clear pending_confirmation_id on all conversations owned by a user."""
    await db.conversations.update_many(
        {"user_id": user_id, "pending_confirmation_id": {"$ne": None}},
        {"$set": {"pending_confirmation_id": None, "updated_at": datetime.now(timezone.utc)}},
        session=session,
    )


async def list_conversations(
    db: AsyncDatabase,
    user_id: str,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    docs = (
        await db.conversations.find({"user_id": user_id}, {"messages": {"$slice": 0}})
        .sort("updated_at", -1)
        .to_list(length=limit)
    )
    summaries = []
    for d in docs:
        full = await db.conversations.find_one({"id": d["id"], "user_id": user_id}, {"messages": 1})
        count = len(full.get("messages", [])) if full else 0
        summaries.append(
            {
                "id": d["id"],
                "title": d.get("title", "New order chat"),
                "created_at": d["created_at"].isoformat() if isinstance(d["created_at"], datetime) else str(d["created_at"]),
                "updated_at": d["updated_at"].isoformat() if isinstance(d["updated_at"], datetime) else str(d["updated_at"]),
                "message_count": count,
            }
        )
    return summaries


async def get_conversation_detail(
    db: AsyncDatabase,
    user_id: str,
    conversation_id: str,
) -> Optional[Dict[str, Any]]:
    doc = await db.conversations.find_one({"id": conversation_id, "user_id": user_id})
    if not doc:
        return None
    previews = []
    for message in doc.get("messages", []):
        preview = message.get("preview")
        if preview is None:
            continue
        if not isinstance(preview, dict) or not isinstance(preview.get("confirmation_id"), str):
            message["preview"] = {"status": "Invalidated"}
            continue
        previews.append(preview)
    if previews:
        records = await db.confirmations.find({
            "user_id": user_id, "confirmation_id": {"$in": [p["confirmation_id"] for p in previews]}
        }).to_list(length=None)
        by_id = {r["confirmation_id"]: r for r in records}
        for preview in previews:
            preview["status"] = status_for(by_id.get(preview["confirmation_id"]), doc.get("pending_confirmation_id"), preview)
    return {
        "id": doc["id"],
        "title": doc.get("title", "New order chat"),
        "created_at": doc["created_at"].isoformat() if isinstance(doc["created_at"], datetime) else str(doc["created_at"]),
        "updated_at": doc["updated_at"].isoformat() if isinstance(doc["updated_at"], datetime) else str(doc["updated_at"]),
        "message_count": len(doc.get("messages", [])),
        "messages": public_chat(doc.get("messages", [])),
        "last_restaurant_id": doc.get("last_restaurant_id"),
        "last_dish_ids": doc.get("last_dish_ids", []),
        "last_order_id": doc.get("last_order_id"),
        "active_budget_limit": doc.get("active_budget_limit"),
    }
