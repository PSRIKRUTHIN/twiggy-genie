"""Real remote MCP server using the official Python MCP SDK + Streamable HTTP.

Served cleanly at exact `/mcp` (zero trailing-slash 307 redirects) inside FastAPI
via `MCPStreamableAuthDispatcher`. Every request is authenticated with the user's
JWT bearer token before any MCP tool executes.
"""

from __future__ import annotations

from typing import List, Optional

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from typing_extensions import Annotated

from backend.config import get_settings
from backend.database import get_database
from backend.mcp_server.auth import get_authenticated_mcp_user
from backend.mcp_server.tools import (
    exec_add_to_cart,
    exec_cancel_order,
    exec_confirm_high_value_order,
    exec_get_menu,
    exec_get_order_history,
    exec_get_profile,
    exec_place_order,
    exec_preview_order,
    exec_remove_from_cart,
    exec_search_restaurants,
    exec_track_order,
    exec_update_cart_item,
    exec_view_cart,
)
from backend.schemas.mcp_tools import (
    AddToCartOutput,
    CancelOrderOutput,
    ConfirmHighValueOrderOutput,
    GetMenuOutput,
    GetOrderHistoryOutput,
    GetProfileOutput,
    PlaceOrderOutput,
    PreviewOrderOutput,
    SearchRestaurantsOutput,
    TrackOrderOutput,
    ViewCartOutput,
)

_settings = get_settings()

mcp_server = FastMCP(
    name="Twiggy Genie MCP Server",
    instructions=(
        "AI-powered food ordering MCP server with deterministic safety guardrails. "
        "All orders are simulated. You MUST call preview_order and obtain explicit "
        "user approval before calling place_order. Orders strictly above ₹2,000 "
        "require a server-recorded second-stage approval via confirm_high_value_order "
        "and its returned high_value_confirmation_token."
    ),
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_settings.mcp_allowed_hosts,
        allowed_origins=_settings.allowed_origins,
    ),
)


@mcp_server.tool(
    name="search_restaurants",
    description=(
        "Search open restaurants and dishes filtered by user diet, allergens, city, "
        "cuisine, spice level, price, rating, and Haversine delivery ETA."
    ),
)
async def search_restaurants(
    city: Annotated[Optional[str], Field(max_length=64)] = None,
    restaurant_name: Annotated[Optional[str], Field(max_length=120)] = None,
    dish_name: Annotated[Optional[str], Field(max_length=120)] = None,
    dish_category: Optional[str] = None,
    max_total: Annotated[Optional[float], Field(gt=0)] = None,
    portions: Annotated[int, Field(ge=1, le=25)] = 1,
    cuisine: Annotated[Optional[str], Field(max_length=64)] = None,
    veg_only: Optional[bool] = None,
    jain_only: Optional[bool] = None,
    exclude_allergens: Optional[List[str]] = None,
    min_price: Annotated[Optional[float], Field(ge=0)] = None,
    max_price: Annotated[Optional[float], Field(ge=0)] = None,
    min_rating: Annotated[Optional[float], Field(ge=0, le=5)] = None,
    min_spice: Annotated[Optional[int], Field(ge=0, le=5)] = None,
    max_spice: Annotated[Optional[int], Field(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[Optional[int], Field(ge=1, le=180)] = None,
    open_only: bool = True,
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> SearchRestaurantsOutput:
    return await exec_search_restaurants(
        get_database(),
        get_authenticated_mcp_user(),
        city=city,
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
    )


@mcp_server.tool(
    name="get_menu",
    description=(
        "Retrieve a restaurant's menu annotated with safety compatibility, allergens, "
        "veg_type, jain_friendly status, spice level, and delivery ETA."
    ),
)
async def get_menu(
    restaurant_id: Annotated[str, Field(min_length=1, max_length=32)],
    include_incompatible: bool = False,
) -> GetMenuOutput:
    return await exec_get_menu(
        get_database(),
        get_authenticated_mcp_user(),
        restaurant_id=restaurant_id,
        include_incompatible=include_incompatible,
    )


@mcp_server.tool(
    name="add_to_cart",
    description=(
        "Add a dish to the authenticated user's cart after enforcing open-restaurant, "
        "diet, allergen, and positive integer quantity checks."
    ),
)
async def add_to_cart(
    dish_id: Annotated[str, Field(min_length=1, max_length=32)],
    quantity: Annotated[int, Field(ge=1, le=25)] = 1,
    replace_dish_id: Optional[str] = None,
    expected_version: Optional[int] = None,
    replace_other_restaurant: bool = False,
) -> AddToCartOutput:
    return await exec_add_to_cart(
        get_database(),
        get_authenticated_mcp_user(),
        dish_id=dish_id,
        quantity=quantity,
        replace_dish_id=replace_dish_id, expected_version=expected_version,
        replace_other_restaurant=replace_other_restaurant,
    )


@mcp_server.tool(
    name="view_cart",
    description=(
        "View the authenticated user's current cart with itemized totals, delivery fee, "
        "taxes, ETA, budget status, and high-value confirmation flag."
    ),
)
async def view_cart(
    budget_override: Annotated[Optional[float], Field(gt=0, le=100000)] = None,
) -> ViewCartOutput:
    return await exec_view_cart(
        get_database(),
        get_authenticated_mcp_user(),
        budget_override=budget_override,
    )


@mcp_server.tool(
    name="preview_order",
    description=(
        "Revalidate cart safety & budget and issue a single-use, TTL-bound "
        "confirmation_id required before calling place_order."
    ),
)
async def preview_order(
    budget_override: Annotated[Optional[float], Field(gt=0, le=100000)] = None,
) -> PreviewOrderOutput:
    return await exec_preview_order(
        get_database(),
        get_authenticated_mcp_user(),
        budget_override=budget_override,
    )


@mcp_server.tool(
    name="confirm_high_value_order",
    description=(
        "Complete the mandatory server-recorded second confirmation stage for a previewed "
        "order strictly above ₹2,000. Returns a one-time high_value_confirmation_token "
        "required by place_order."
    ),
)
async def confirm_high_value_order(
    confirmation_id: Annotated[str, Field(min_length=8, max_length=128)],
    acknowledge_amount_inr: Annotated[float, Field(gt=0)],
) -> ConfirmHighValueOrderOutput:
    return await exec_confirm_high_value_order(
        get_database(),
        get_authenticated_mcp_user(),
        confirmation_id=confirmation_id,
        acknowledge_amount_inr=acknowledge_amount_inr,
    )


@mcp_server.tool(
    name="place_order",
    description=(
        "Place a simulated order atomically using a valid unexpired confirmation_id from "
        "preview_order. Orders strictly above ₹2,000 require a valid server-issued "
        "high_value_confirmation_token from confirm_high_value_order (boolean bypass is rejected)."
    ),
)
async def place_order(
    confirmation_id: Annotated[str, Field(min_length=8, max_length=128)],
    high_value_confirmation_token: Annotated[Optional[str], Field(max_length=128)] = None,
) -> PlaceOrderOutput:
    return await exec_place_order(
        get_database(),
        get_authenticated_mcp_user(),
        confirmation_id=confirmation_id,
        high_value_confirmation_token=high_value_confirmation_token,
    )


@mcp_server.tool(
    name="track_order",
    description=(
        "Track the persistent simulated lifecycle of an order owned by the authenticated user "
        "(PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED)."
    ),
)
async def track_order(
    order_id: Annotated[str, Field(min_length=4, max_length=64)],
) -> TrackOrderOutput:
    return await exec_track_order(
        get_database(),
        get_authenticated_mcp_user(),
        order_id=order_id,
    )


@mcp_server.tool(
    name="cancel_order",
    description=(
        "Cancel an order owned by the authenticated user if it has not yet reached OUT_FOR_DELIVERY."
    ),
)
async def cancel_order(
    order_id: Annotated[str, Field(min_length=4, max_length=64)],
    reason: Annotated[Optional[str], Field(max_length=200)] = "Cancelled by user",
) -> CancelOrderOutput:
    return await exec_cancel_order(
        get_database(),
        get_authenticated_mcp_user(),
        order_id=order_id,
        reason=reason,
    )


# Supporting MCP tools
@mcp_server.tool(
    name="update_cart_item",
    description="Update the quantity of a dish already in the user's cart. Invalidates pending confirmations.",
)
async def update_cart_item(
    dish_id: Annotated[str, Field(min_length=1, max_length=32)],
    quantity: Annotated[int, Field(ge=1, le=25)],
) -> AddToCartOutput:
    return await exec_update_cart_item(
        get_database(),
        get_authenticated_mcp_user(),
        dish_id=dish_id,
        quantity=quantity,
    )


@mcp_server.tool(
    name="remove_from_cart",
    description="Remove a dish from the user's cart. Invalidates pending confirmations.",
)
async def remove_from_cart(
    dish_id: Annotated[str, Field(min_length=1, max_length=32)],
) -> ViewCartOutput:
    return await exec_remove_from_cart(
        get_database(),
        get_authenticated_mcp_user(),
        dish_id=dish_id,
    )


@mcp_server.tool(
    name="get_profile",
    description=(
        "Return the authenticated user's profile, delivery address, city, diet preference, "
        "allergens, and default budget."
    ),
)
async def get_profile() -> GetProfileOutput:
    return await exec_get_profile(get_database(), get_authenticated_mcp_user())


@mcp_server.tool(
    name="get_order_history",
    description="List past simulated orders belonging strictly to the authenticated user.",
)
async def get_order_history(
    limit: Annotated[int, Field(ge=1, le=100)] = 15,
) -> GetOrderHistoryOutput:
    return await exec_get_order_history(
        get_database(),
        get_authenticated_mcp_user(),
        limit=limit,
    )


def get_mcp_streamable_http_app():
    """Return the Starlette ASGI app serving MCP over Streamable HTTP at exact /mcp."""
    return mcp_server.streamable_http_app()
