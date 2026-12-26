"""Typed Pydantic input and output schemas for all Twiggy Genie MCP tools.

Provides strict runtime validation and explicit JSON Schema generation for
FastMCP's `inputSchema` / `outputSchema` contract across all 8 mandatory tools
plus supporting cart, profile, history, and high-value confirmation tools.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.commerce import (
    CartItemDetail,
    CartResponse,
    DishResponse,
    OrderPreviewResponse,
    OrderResponse,
    RestaurantSummary,
)


class MCPErrorDetail(BaseModel):
    code: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class MCPToolResultBase(BaseModel):
    ok: bool
    tool: str
    error: Optional[MCPErrorDetail] = None


# ---------------------------------------------------------------------------
# 1. search_restaurants
# ---------------------------------------------------------------------------

class SearchRestaurantsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: Optional[str] = Field(default=None, max_length=64)
    restaurant_name: Optional[str] = Field(default=None, max_length=120)
    dish_name: Optional[str] = Field(default=None, max_length=120)
    dish_category: Optional[str] = None
    max_total: Optional[float] = Field(default=None, gt=0)
    portions: int = Field(default=1, ge=1, le=25)
    cuisine: Optional[str] = Field(default=None, max_length=64)
    veg_only: Optional[bool] = None
    jain_only: Optional[bool] = None
    exclude_allergens: Optional[List[str]] = None
    min_price: Optional[float] = Field(default=None, ge=0)
    max_price: Optional[float] = Field(default=None, ge=0)
    min_rating: Optional[float] = Field(default=None, ge=0, le=5)
    min_spice: Optional[int] = Field(default=None, ge=0, le=5)
    max_spice: Optional[int] = Field(default=None, ge=0, le=5)
    max_eta_minutes: Optional[int] = Field(default=None, ge=1, le=180)
    open_only: bool = True
    limit: int = Field(default=10, ge=1, le=50)


class SearchRestaurantsData(BaseModel):
    reason: Optional[str] = None
    city: Optional[str] = None
    count: int
    applied_diet: Optional[str] = None
    excluded_allergens: List[str] = Field(default_factory=list)
    restaurants: List[RestaurantSummary] = Field(default_factory=list)


class SearchRestaurantsOutput(MCPToolResultBase):
    data: Optional[SearchRestaurantsData] = None


# ---------------------------------------------------------------------------
# 2. get_menu
# ---------------------------------------------------------------------------

class GetMenuInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str = Field(..., min_length=1, max_length=32)
    include_incompatible: bool = False


class GetMenuData(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: Optional[float] = None
    estimated_eta_minutes: Optional[int] = None
    dish_count: int = 0
    dishes: List[DishResponse] = Field(default_factory=list)


class GetMenuOutput(MCPToolResultBase):
    data: Optional[GetMenuData] = None


# ---------------------------------------------------------------------------
# 3. add_to_cart
# ---------------------------------------------------------------------------

class AddToCartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=25)
    replace_dish_id: Optional[str] = Field(default=None, min_length=1, max_length=32)
    expected_version: Optional[int] = Field(default=None, ge=0)
    replace_other_restaurant: bool = False


class AddToCartOutput(MCPToolResultBase):
    data: Optional[CartResponse] = None


# ---------------------------------------------------------------------------
# 4. view_cart
# ---------------------------------------------------------------------------

class ViewCartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_override: Optional[float] = Field(default=None, gt=0, le=100000)


class ViewCartOutput(MCPToolResultBase):
    data: Optional[CartResponse] = None


# ---------------------------------------------------------------------------
# 5. preview_order
# ---------------------------------------------------------------------------

class PreviewOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_override: Optional[float] = Field(default=None, gt=0, le=100000)


class PreviewOrderOutput(MCPToolResultBase):
    data: Optional[OrderPreviewResponse] = None


# ---------------------------------------------------------------------------
# 6. place_order (plus supporting confirm_high_value_order)
# ---------------------------------------------------------------------------

class PlaceOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=8, max_length=128)
    high_value_confirmation_token: Optional[str] = Field(default=None, max_length=128)


class PlaceOrderOutput(MCPToolResultBase):
    data: Optional[OrderResponse] = None


class ConfirmHighValueOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=8, max_length=128)
    acknowledge_amount_inr: float = Field(..., gt=0)


class ConfirmHighValueOrderData(BaseModel):
    confirmation_id: str
    high_value_confirmed: bool
    high_value_confirmation_token: str
    total: float


class ConfirmHighValueOrderOutput(MCPToolResultBase):
    data: Optional[ConfirmHighValueOrderData] = None


# ---------------------------------------------------------------------------
# 7. track_order
# ---------------------------------------------------------------------------

class TrackOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(..., min_length=4, max_length=64)


class TrackOrderOutput(MCPToolResultBase):
    data: Optional[OrderResponse] = None


# ---------------------------------------------------------------------------
# 8. cancel_order
# ---------------------------------------------------------------------------

class CancelOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(..., min_length=4, max_length=64)
    reason: Optional[str] = Field(default="Cancelled by user", max_length=200)


class CancelOrderOutput(MCPToolResultBase):
    data: Optional[OrderResponse] = None


# ---------------------------------------------------------------------------
# Supporting tools
# ---------------------------------------------------------------------------

class UpdateCartItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(..., ge=1, le=25)


class RemoveFromCartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)


class ProfileData(BaseModel):
    id: str
    name: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    diet: Optional[str] = None
    allergens: List[str] = Field(default_factory=list)
    default_budget: Optional[float] = None


class GetProfileOutput(MCPToolResultBase):
    data: Optional[ProfileData] = None


class GetOrderHistoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=15, ge=1, le=100)


class OrderHistoryData(BaseModel):
    count: int
    orders: List[OrderResponse] = Field(default_factory=list)


class GetOrderHistoryOutput(MCPToolResultBase):
    data: Optional[OrderHistoryData] = None


# Convenience re-export so callers inspecting schemas find item shape easily
__all__ = [
    "MCPErrorDetail",
    "MCPToolResultBase",
    "CartItemDetail",
    "SearchRestaurantsInput",
    "SearchRestaurantsData",
    "SearchRestaurantsOutput",
    "GetMenuInput",
    "GetMenuData",
    "GetMenuOutput",
    "AddToCartInput",
    "AddToCartOutput",
    "ViewCartInput",
    "ViewCartOutput",
    "PreviewOrderInput",
    "PreviewOrderOutput",
    "PlaceOrderInput",
    "PlaceOrderOutput",
    "ConfirmHighValueOrderInput",
    "ConfirmHighValueOrderData",
    "ConfirmHighValueOrderOutput",
    "TrackOrderInput",
    "TrackOrderOutput",
    "CancelOrderInput",
    "CancelOrderOutput",
    "UpdateCartItemInput",
    "RemoveFromCartInput",
    "ProfileData",
    "GetProfileOutput",
    "GetOrderHistoryInput",
    "OrderHistoryData",
    "GetOrderHistoryOutput",
]
