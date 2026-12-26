"""Commerce REST API routes: restaurants, menus, cart, preview, orders, live SSE tracking, recommendations."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from backend.database import get_database
from backend.routes.deps import get_current_user, raise_for_guardrail
from backend.schemas.commerce import (
    CancelOrderRequest,
    CartItemRequest,
    CartItemUpdateRequest,
    CartResponse,
    HighValueConfirmRequest,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    PlaceOrderRequest,
)
from backend.services.commerce import (
    add_dish_to_cart,
    build_cart_response,
    cancel_user_order,
    clear_user_cart,
    create_order_preview,
    get_order_by_id,
    get_restaurant_menu,
    list_user_orders,
    place_confirmed_order,
    remove_cart_item,
    search_restaurants_and_dishes,
    update_cart_item_quantity,
)
from backend.services.confirmation import grant_high_value_confirmation
from backend.services.guardrails import GuardrailViolationError
from backend.services.recommendations import build_preference_memory, fetch_weather_context

router = APIRouter(prefix="/api", tags=["commerce"])


@router.get("/restaurants")
async def search_restaurants(
    city: Optional[str] = Query(default=None),
    restaurant_name: Optional[str] = Query(default=None),
    dish_name: Optional[str] = Query(default=None),
    cuisine: Optional[str] = Query(default=None),
    veg_only: Optional[bool] = Query(default=None),
    jain_only: Optional[bool] = Query(default=None),
    allergens: Optional[str] = Query(default=None, description="Comma-separated allergens to exclude"),
    min_price: Optional[float] = Query(default=None, ge=0),
    max_price: Optional[float] = Query(default=None, ge=0),
    min_rating: Optional[float] = Query(default=None, ge=0, le=5),
    min_spice: Optional[int] = Query(default=None, ge=0, le=5),
    max_spice: Optional[int] = Query(default=None, ge=0, le=5),
    max_eta_minutes: Optional[int] = Query(default=None, ge=1, le=180),
    open_only: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=50),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    exclude_list = (
        [a.strip().lower() for a in allergens.split(",") if a.strip()]
        if allergens
        else None
    )
    try:
        results = await search_restaurants_and_dishes(
            get_database(),
            user,
            city=city,
            restaurant_name=restaurant_name,
            dish_name=dish_name,
            cuisine=cuisine,
            veg_only=veg_only,
            jain_only=jain_only,
            exclude_allergens=exclude_list,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            min_spice=min_spice,
            max_spice=max_spice,
            max_eta_minutes=max_eta_minutes,
            open_only=open_only,
            limit=limit,
            include_untrusted_note=True,
        )
        return {"count": len(results), "restaurants": results}
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.get("/restaurants/{restaurant_id}/menu")
async def restaurant_menu(
    restaurant_id: str,
    include_incompatible: bool = Query(default=True),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        return await get_restaurant_menu(
            get_database(),
            user,
            restaurant_id=restaurant_id,
            include_incompatible=include_incompatible,
            include_untrusted_note=True,
        )
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.get("/cart", response_model=CartResponse)
async def get_cart(
    budget_override: Optional[float] = Query(default=None, gt=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> CartResponse:
    cart = await build_cart_response(get_database(), user, budget_override=budget_override)
    return CartResponse(**cart)


@router.post("/cart/items", response_model=CartResponse)
async def add_cart_item(
    payload: CartItemRequest,
    replace_other_restaurant: bool = Query(default=False),
    user: Dict[str, Any] = Depends(get_current_user),
) -> CartResponse:
    try:
        cart = await add_dish_to_cart(
            get_database(),
            user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
            replace_other_restaurant=replace_other_restaurant,
        )
        return CartResponse(**cart)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.patch("/cart/items/{dish_id}", response_model=CartResponse)
async def update_cart_item(
    dish_id: str,
    payload: CartItemUpdateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> CartResponse:
    try:
        cart = await update_cart_item_quantity(get_database(), user, dish_id=dish_id, quantity=payload.quantity)
        return CartResponse(**cart)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.delete("/cart/items/{dish_id}", response_model=CartResponse)
async def delete_cart_item(
    dish_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> CartResponse:
    try:
        cart = await remove_cart_item(get_database(), user, dish_id=dish_id)
        return CartResponse(**cart)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.delete("/cart", response_model=CartResponse)
async def empty_cart(user: Dict[str, Any] = Depends(get_current_user)) -> CartResponse:
    cart = await clear_user_cart(get_database(), user)
    return CartResponse(**cart)


@router.post("/orders/preview", response_model=OrderPreviewResponse)
async def preview_order(
    payload: OrderPreviewRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> OrderPreviewResponse:
    try:
        preview = await create_order_preview(
            get_database(), user, budget_override=payload.budget_override
        )
        return OrderPreviewResponse(**preview)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.post("/orders/confirm-high-value")
async def confirm_high_value(
    payload: HighValueConfirmRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Explicit second-stage confirmation endpoint for orders strictly above ₹2,000."""
    try:
        record = await grant_high_value_confirmation(
            get_database(),
            user_id=user["id"],
            confirmation_id=payload.confirmation_id,
            acknowledge_amount_inr=payload.acknowledge_amount_inr,
        )
        return {
            "confirmation_id": record["confirmation_id"],
            "high_value_confirmed": True,
            "high_value_confirmation_token": record["high_value_confirmation_token"],
        }
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.post("/orders/place", response_model=OrderResponse)
async def place_order(
    payload: PlaceOrderRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> OrderResponse:
    try:
        order = await place_confirmed_order(
            get_database(),
            user,
            confirmation_id=payload.confirmation_id,
            high_value_confirmation_token=payload.high_value_confirmation_token,
        )
        return OrderResponse(**order)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.get("/orders", response_model=List[OrderResponse])
async def order_history(
    limit: int = Query(default=30, ge=1, le=100),
    user: Dict[str, Any] = Depends(get_current_user),
) -> List[OrderResponse]:
    orders = await list_user_orders(get_database(), user, limit=limit)
    return [OrderResponse(**o) for o in orders]


@router.get("/orders/{order_id}", response_model=OrderResponse)
async def track_order(
    order_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> OrderResponse:
    try:
        order = await get_order_by_id(get_database(), user, order_id=order_id)
        return OrderResponse(**order)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.get("/orders/{order_id}/stream")
async def stream_order_status(
    order_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> StreamingResponse:
    """Push live simulated order lifecycle updates via SSE (G3)."""
    db = get_database()

    async def event_gen():
        last_status = None
        for _ in range(120):
            try:
                order = await get_order_by_id(db, user, order_id=order_id)
            except GuardrailViolationError as exc:
                yield f"event: error\ndata: {json.dumps({'code': exc.code, 'message': exc.message})}\n\n"
                return
            if order["status"] != last_status:
                last_status = order["status"]
                yield f"event: status\ndata: {json.dumps(order, default=str)}\n\n"
            if order["status"] in {"DELIVERED", "CANCELLED"}:
                yield f"event: done\ndata: {json.dumps({'status': order['status']})}\n\n"
                return
            else:
                yield ": keepalive\n\n"
            await asyncio.sleep(5.0)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/orders/{order_id}/cancel", response_model=OrderResponse)
async def cancel_order(
    order_id: str,
    payload: CancelOrderRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> OrderResponse:
    try:
        order = await cancel_user_order(get_database(), user, order_id=order_id, reason=payload.reason)
        return OrderResponse(**order)
    except GuardrailViolationError as exc:
        raise_for_guardrail(exc)
        raise


@router.get("/recommendations/context")
async def recommendations_context(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    db = get_database()
    memory = await build_preference_memory(db, user)
    weather = await fetch_weather_context(
        float(user.get("lat", 12.9716)),
        float(user.get("lng", 77.5946)),
    )
    return {"memory": memory, "weather": weather}
