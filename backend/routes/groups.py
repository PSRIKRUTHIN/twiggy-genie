"""Group ordering REST API routes with shareable codes and owner-only finalize."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from backend.database import get_database
from backend.routes.deps import get_current_user, raise_for_guardrail
from backend.schemas.group import (
    GroupFinalizeRequest,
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
