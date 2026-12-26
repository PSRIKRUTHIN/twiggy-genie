"""Persistent timestamp-based simulated order lifecycle engine.

Orders advance deterministically using UTC timestamps stored in MongoDB:
PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED

Because progression is computed from `placed_at`, order states remain accurate
even after backend restarts or horizontal scaling. All orders are explicitly
marked as simulated (`is_simulated: True`).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

from backend.models.entities import (
    ORDER_PROGRESSION,
    ORDER_STAGE_OFFSETS_SECONDS,
    OrderStatus,
)


def _as_utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def compute_order_lifecycle(
    order_doc: Dict[str, Any],
    now: datetime | None = None,
) -> Tuple[OrderStatus, List[Dict[str, Any]], bool]:
    """Return (current_status, timeline_steps, can_cancel) from persistent timestamps."""
    current_time = now or datetime.now(timezone.utc)
    placed_at = _as_utc(order_doc.get("placed_at"))

    if order_doc.get("status") == OrderStatus.CANCELLED.value or order_doc.get("cancelled_at"):
        cancelled_at = _as_utc(order_doc.get("cancelled_at") or current_time)
        timeline = [
            {
                "status": OrderStatus.PLACED.value,
                "timestamp": placed_at.isoformat(),
                "completed": True,
                "active": False,
            },
            {
                "status": OrderStatus.CANCELLED.value,
                "timestamp": cancelled_at.isoformat(),
                "completed": True,
                "active": True,
            },
        ]
        return OrderStatus.CANCELLED, timeline, False

    elapsed = max(0.0, (current_time - placed_at).total_seconds())
    current_status = OrderStatus.PLACED
    for stage in ORDER_PROGRESSION:
        if elapsed >= ORDER_STAGE_OFFSETS_SECONDS[stage]:
            current_status = stage

    active_idx = ORDER_PROGRESSION.index(current_status)
    timeline = []
    for idx, stage in enumerate(ORDER_PROGRESSION):
        stage_time = placed_at + timedelta(seconds=ORDER_STAGE_OFFSETS_SECONDS[stage])
        timeline.append(
            {
                "status": stage.value,
                "timestamp": stage_time.isoformat() if idx <= active_idx else None,
                "completed": idx < active_idx or (idx == active_idx and stage == OrderStatus.DELIVERED),
                "active": idx == active_idx and stage != OrderStatus.DELIVERED,
            }
        )

    can_cancel = current_status in {
        OrderStatus.PLACED,
        OrderStatus.ACCEPTED,
        OrderStatus.PREPARING,
    }
    return current_status, timeline, can_cancel


def simulation_clock(order, now=None):
    placed = _as_utc(order["placed_at"])
    duration = ORDER_STAGE_OFFSETS_SECONDS[OrderStatus.DELIVERED]
    elapsed = ((now or datetime.now(timezone.utc)) - placed).total_seconds()
    cancelled = order.get("cancelled_at") or order.get("status") == OrderStatus.CANCELLED.value
    return placed, 0 if cancelled else max(0, duration - max(0, int(elapsed)))
