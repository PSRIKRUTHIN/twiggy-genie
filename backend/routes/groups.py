"""Group ordering REST API routes with shareable codes and owner-only finalize."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from backend.database import get_database
from backend.routes.deps import get_current_user, raise_for_guardrail
from backend.schemas.group import (
    GroupFinalizeRequest,
    GroupItemEdit,
    GroupHighValueConfirmRequest,
    GroupOrderAddItemRequest,
    GroupOrderCreateRequest,
    GroupOrderJoinRequest,
    GroupOrderResponse,
)
from backend.services.commerce import (
    add_item_to_group_order,
    create_group_order,
    finalize_group_order,
    get_group_order_by_id,
    grant_group_high_value_confirmation,
    preview_group,
    join_group_order,
    list_user_group_orders,
)
from backend.services.guardrails import GuardrailViolationError

router = APIRouter(prefix="/api/groups", tags=["groups"])


@router.get("/restaurants")
async def group_restaurants(user=Depends(get_current_user)):
    """Open and closed venues independent of the host's personal dish filters."""
    from backend.services.commerce import _user_coords
    from backend.services.eta import calculate_eta_minutes, haversine_km
    from backend.config import get_settings
    db = get_database()
    fields = {k: 1 for k in ("id", "name", "city", "cuisine", "rating", "is_open", "lat", "lng")}
    rows = await db.restaurants.find({"city": user["city"]}, {**fields, "_id": 0}).sort("name", 1).to_list(None)
    minima = {}
    async for dish in db.dishes.find({"restaurant_id": {"$in": [r["id"] for r in rows]}},
                                      {"restaurant_id": 1, "prep_minutes": 1}):
        rid = dish["restaurant_id"]
        minima[rid] = min(minima.get(rid, dish["prep_minutes"]), dish["prep_minutes"])
    settings = get_settings()
    for rest in rows:
        if rest["id"] in minima and rest["is_open"]:
            rest["eta"] = calculate_eta_minutes(minima[rest["id"]],
                haversine_km(*_user_coords(user), rest["lat"], rest["lng"]),
                settings.delivery_speed_kmh, settings.delivery_pickup_buffer_minutes)
    return rows


@router.get("", response_model=List[GroupOrderResponse])
async def my_groups(user: Dict[str, Any] = Depends(get_current_user)) -> List[GroupOrderResponse]:
    groups = await list_user_group_orders(get_database(), user["id"])
    return [GroupOrderResponse(**g) for g in groups]


@router.post("", response_model=GroupOrderResponse)
async def create_group(
    payload: GroupOrderCreateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> GroupOrderResponse:
    try:
        group = await create_group_order(get_database(), user, payload.title, payload.restaurant_id)
        return GroupOrderResponse(**group)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.post("/join", response_model=GroupOrderResponse)
async def join_group(
    payload: GroupOrderJoinRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> GroupOrderResponse:
    try:
        group = await join_group_order(get_database(), user, payload.share_code)
        return GroupOrderResponse(**group)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.get("/{group_id}", response_model=GroupOrderResponse)
async def get_group(
    group_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> GroupOrderResponse:
    try:
        group = await get_group_order_by_id(get_database(), group_id, user_id=user["id"])
        return GroupOrderResponse(**group)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.post("/{group_id}/items", response_model=GroupOrderResponse)
async def add_group_item(
    group_id: str,
    payload: GroupOrderAddItemRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> GroupOrderResponse:
    try:
        group = await add_item_to_group_order(
            get_database(), user, group_id, payload.dish_id, payload.quantity
        )
        return GroupOrderResponse(**group)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.patch("/{group_id}/items/{dish_id}", response_model=GroupOrderResponse)
async def edit_item(group_id: str, dish_id: str, payload: GroupItemEdit,
                    user: Dict[str, Any] = Depends(get_current_user)):
    try:
        return await add_item_to_group_order(get_database(), user, group_id, dish_id,
                                             payload.quantity, absolute=True)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)


@router.post("/{group_id}/preview")
async def preview(group_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    try:
        return await preview_group(get_database(), user, group_id)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)


@router.post("/{group_id}/confirm-high-value")
async def confirm_group_high_value(
    group_id: str,
    payload: GroupHighValueConfirmRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Explicit server-recorded second-stage confirmation for group orders strictly above ₹2,000."""
    try:
        return await grant_group_high_value_confirmation(
            get_database(),
            user,
            group_id,
            payload.acknowledge_amount_inr,
        )
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.post("/{group_id}/finalize")
async def finalize_group(
    group_id: str,
    payload: GroupFinalizeRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        return await finalize_group_order(
            get_database(),
            user,
            group_id,
            confirmation_id=payload.confirmation_id,
            high_value_confirmation_token=payload.high_value_confirmation_token,
        )
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise
