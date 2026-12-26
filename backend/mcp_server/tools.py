"""Shared MCP tool handlers backed by strict Pydantic schemas & MongoDB services.

Implements the 8 mandatory MCP tools with exact required names:
1. search_restaurants
2. get_menu
3. add_to_cart
4. view_cart
5. preview_order
6. place_order
7. track_order
8. cancel_order

Plus 5 supporting tools:
- confirm_high_value_order (mandatory second-stage approval above ₹2,000)
- update_cart_item
- remove_from_cart
- get_profile
- get_order_history

Every tool delegates to the exact same MongoDB commerce services & deterministic
safety guardrails used by REST endpoints. Untrusted restaurant descriptions are
intentionally excluded from all LLM-facing outputs.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pymongo.asynchronous.database import AsyncDatabase

from backend.schemas.mcp_tools import (
    AddToCartOutput,
    CancelOrderOutput,
    ConfirmHighValueOrderData,
    ConfirmHighValueOrderOutput,
    GetMenuData,
    GetMenuOutput,
    GetOrderHistoryOutput,
    GetProfileOutput,
    MCPErrorDetail,
    OrderHistoryData,
    PlaceOrderOutput,
    PreviewOrderOutput,
    ProfileData,
    SearchRestaurantsData,
    SearchRestaurantsOutput,
    TrackOrderOutput,
    ViewCartOutput,
)
from backend.services.commerce import (
    add_dish_to_cart,
    build_cart_response,
    cancel_user_order,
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


def _err(tool_name: str, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> MCPErrorDetail:
    return MCPErrorDetail(code=code, message=message, details=details or {})


async def exec_search_restaurants(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    city: Optional[str] = None,
    restaurant_name: Optional[str] = None,
    dish_name: Optional[str] = None,
    dish_category: Optional[str] = None,
    max_total: Optional[float] = None,
    portions: int = 1,
    cuisine: Optional[str] = None,
    veg_only: Optional[bool] = None,
    jain_only: Optional[bool] = None,
    exclude_allergens: Optional[List[str]] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    min_rating: Optional[float] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
    open_only: bool = True,
    limit: int = 10,
) -> SearchRestaurantsOutput:
    try:
        from backend.services.search_reason import explain_empty
        effective_city = city or user.get("city")
        filters = dict(
            city=effective_city,
            restaurant_name=restaurant_name,
            dish_name=dish_name,
            dish_category=dish_category,
            max_total=max_total,
            portions=portions,
            cuisine=cuisine,
            veg_only=veg_only,
            jain_only=jain_only,
            exclude_allergens=exclude_allergens,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            min_spice=min_spice,
            max_spice=max_spice,
            max_eta_minutes=max_eta_minutes,
            open_only=open_only,
            limit=limit,
            include_untrusted_note=False,
        )
        results = await search_restaurants_and_dishes(db, user, dishes_per_restaurant=None, **filters)
        return SearchRestaurantsOutput(
            ok=True,
            tool="search_restaurants",
            data=SearchRestaurantsData(
                city=effective_city,
                count=len(results),
                reason=None if results else await explain_empty(db, user, filters),
                applied_diet=user.get("diet"),
                excluded_allergens=list(
                    set(user.get("allergens", [])) | set(exclude_allergens or [])
                ),
                restaurants=results,
            ),
        )
    except GuardrailViolationError as exc:
        return SearchRestaurantsOutput(
            ok=False,
            tool="search_restaurants",
            error=_err("search_restaurants", exc.code, exc.message, exc.details),
        )


async def exec_get_menu(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    restaurant_id: str,
    include_incompatible: bool = False,
) -> GetMenuOutput:
    try:
        menu = await get_restaurant_menu(
            db,
            user,
            restaurant_id=restaurant_id,
            include_incompatible=include_incompatible,
            include_untrusted_note=False,
        )
        return GetMenuOutput(ok=True, tool="get_menu", data=GetMenuData(**menu))
    except GuardrailViolationError as exc:
        return GetMenuOutput(
            ok=False,
            tool="get_menu",
            error=_err("get_menu", exc.code, exc.message, exc.details),
        )


async def exec_add_to_cart(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    dish_id: str,
    quantity: int = 1,
    replace_dish_id: Optional[str] = None,
    expected_version: Optional[int] = None,
    replace_other_restaurant: bool = False,
) -> AddToCartOutput:
    try:
        cart = await add_dish_to_cart(
            db,
            user,
            dish_id=dish_id,
            quantity=quantity,
            replace_dish_id=replace_dish_id, expected_version=expected_version,
            replace_other_restaurant=replace_other_restaurant,
        )
        return AddToCartOutput(ok=True, tool="add_to_cart", data=cart)
    except GuardrailViolationError as exc:
        return AddToCartOutput(
            ok=False,
            tool="add_to_cart",
            error=_err("add_to_cart", exc.code, exc.message, exc.details),
        )


async def exec_view_cart(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    budget_override: Optional[float] = None,
) -> ViewCartOutput:
    try:
        cart = await build_cart_response(db, user, budget_override=budget_override)
        return ViewCartOutput(ok=True, tool="view_cart", data=cart)
    except GuardrailViolationError as exc:
        return ViewCartOutput(
            ok=False,
            tool="view_cart",
            error=_err("view_cart", exc.code, exc.message, exc.details),
        )


async def exec_update_cart_item(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    dish_id: str,
    quantity: int,
) -> AddToCartOutput:
    try:
        cart = await update_cart_item_quantity(db, user, dish_id=dish_id, quantity=quantity)
        return AddToCartOutput(ok=True, tool="update_cart_item", data=cart)
    except GuardrailViolationError as exc:
        return AddToCartOutput(
            ok=False,
            tool="update_cart_item",
            error=_err("update_cart_item", exc.code, exc.message, exc.details),
        )


async def exec_remove_from_cart(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    dish_id: str,
) -> ViewCartOutput:
    try:
        cart = await remove_cart_item(db, user, dish_id=dish_id)
        return ViewCartOutput(ok=True, tool="remove_from_cart", data=cart)
    except GuardrailViolationError as exc:
        return ViewCartOutput(
            ok=False,
            tool="remove_from_cart",
            error=_err("remove_from_cart", exc.code, exc.message, exc.details),
        )


async def exec_preview_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    budget_override: Optional[float] = None,
) -> PreviewOrderOutput:
    try:
        preview = await create_order_preview(db, user, budget_override=budget_override)
        return PreviewOrderOutput(ok=True, tool="preview_order", data=preview)
    except GuardrailViolationError as exc:
        return PreviewOrderOutput(
            ok=False,
            tool="preview_order",
            error=_err("preview_order", exc.code, exc.message, exc.details),
        )


async def exec_confirm_high_value_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    confirmation_id: str,
    acknowledge_amount_inr: float,
) -> ConfirmHighValueOrderOutput:
    try:
        record = await grant_high_value_confirmation(
            db,
            user_id=user["id"],
            confirmation_id=confirmation_id,
            acknowledge_amount_inr=acknowledge_amount_inr,
        )
        return ConfirmHighValueOrderOutput(
            ok=True,
            tool="confirm_high_value_order",
            data=ConfirmHighValueOrderData(
                confirmation_id=record["confirmation_id"],
                high_value_confirmed=True,
                high_value_confirmation_token=record["high_value_confirmation_token"],
                total=round(float(record["total"]), 2),
            ),
        )
    except GuardrailViolationError as exc:
        return ConfirmHighValueOrderOutput(
            ok=False,
            tool="confirm_high_value_order",
            error=_err("confirm_high_value_order", exc.code, exc.message, exc.details),
        )


async def exec_place_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    confirmation_id: str,
    high_value_confirmation_token: Optional[str] = None,
) -> PlaceOrderOutput:
    try:
        order = await place_confirmed_order(
            db,
            user,
            confirmation_id=confirmation_id,
            high_value_confirmation_token=high_value_confirmation_token,
        )
        return PlaceOrderOutput(ok=True, tool="place_order", data=order)
    except GuardrailViolationError as exc:
        return PlaceOrderOutput(
            ok=False,
            tool="place_order",
            error=_err("place_order", exc.code, exc.message, exc.details),
        )


async def exec_track_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    order_id: str,
) -> TrackOrderOutput:
    try:
        order = await get_order_by_id(db, user, order_id=order_id)
        return TrackOrderOutput(ok=True, tool="track_order", data=order)
    except GuardrailViolationError as exc:
        return TrackOrderOutput(
            ok=False,
            tool="track_order",
            error=_err("track_order", exc.code, exc.message, exc.details),
        )


async def exec_cancel_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    order_id: str,
    reason: Optional[str] = "Cancelled by user",
) -> CancelOrderOutput:
    try:
        order = await cancel_user_order(db, user, order_id=order_id, reason=reason)
        return CancelOrderOutput(ok=True, tool="cancel_order", data=order)
    except GuardrailViolationError as exc:
        return CancelOrderOutput(
            ok=False,
            tool="cancel_order",
            error=_err("cancel_order", exc.code, exc.message, exc.details),
        )


async def exec_get_profile(
    db: AsyncDatabase,
    user: Dict[str, Any],
) -> GetProfileOutput:
    del db
    return GetProfileOutput(
        ok=True,
        tool="get_profile",
        data=ProfileData(
            id=user["id"],
            name=user.get("name"),
            email=user.get("email"),
            address=user.get("address"),
            city=user.get("city"),
            lat=user.get("lat"),
            lng=user.get("lng"),
            diet=user.get("diet"),
            allergens=user.get("allergens", []),
            default_budget=user.get("default_budget"),
        ),
    )


async def exec_get_order_history(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    limit: int = 15,
) -> GetOrderHistoryOutput:
    try:
        orders = await list_user_orders(db, user, limit=limit)
        return GetOrderHistoryOutput(
            ok=True,
            tool="get_order_history",
            data=OrderHistoryData(count=len(orders), orders=orders),
        )
    except GuardrailViolationError as exc:
        return GetOrderHistoryOutput(
            ok=False,
            tool="get_order_history",
            error=_err("get_order_history", exc.code, exc.message, exc.details),
        )
