"""Commerce schemas for restaurants, dishes, carts, previews, and orders."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.models.entities import OrderStatus, VegType


class DishResponse(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: Optional[str] = None
    city: Optional[str] = None
    cuisine: Optional[str] = None
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: List[str] = Field(default_factory=list)
    estimated_total: Optional[float] = None
    delivery_fee: Optional[float] = None
    taxes: Optional[float] = None
    price: float
    prep_minutes: int
    rating: float
    eta_minutes: Optional[int] = None
    distance_km: Optional[float] = None
    is_restaurant_open: Optional[bool] = None
    safety_compatible: Optional[bool] = None
    safety_reasons: List[str] = Field(default_factory=list)


class RestaurantSummary(BaseModel):
    """Safe restaurant representation omitting untrusted prompt-injected descriptions."""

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
    matching_dishes: List[DishResponse] = Field(default_factory=list)


class RestaurantDetail(RestaurantSummary):
    # Marked explicitly as untrusted reference text for UI-only display, never fed to LLM
    untrusted_note: Optional[str] = None
    dish_count: int = 0


class CartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(..., ge=1, le=25)


class CartItemUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=1, le=25)


class CartItemDetail(BaseModel):
    dish_id: str
    restaurant_id: str
    restaurant_name: str
    dish_name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: List[str]
    unit_price: float
    quantity: int
    line_total: float
    prep_minutes: int


class CartResponse(BaseModel):
    user_id: str
    restaurant_id: Optional[str] = None
    restaurant_name: Optional[str] = None
    items: List[CartItemDetail] = Field(default_factory=list)
    item_count: int = 0
    subtotal: float = 0.0
    delivery_fee: float = 0.0
    taxes: float = 0.0
    total: float = 0.0
    estimated_eta_minutes: Optional[int] = None
    distance_km: Optional[float] = None
    version: int = 0
    budget_limit: Optional[float] = None
    within_budget: bool = True
    requires_high_value_confirm: bool = False
    is_simulated: bool = True


class OrderPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_override: Optional[float] = Field(default=None, gt=0, le=100000)


class OrderPreviewResponse(BaseModel):
    budget_limit: Optional[float] = None
    within_budget: bool = True
    confirmation_id: str
    expires_at: str
    expires_in_seconds: int
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    delivery_address: str
    city: str
    items: List[CartItemDetail]
    subtotal: float
    delivery_fee: float
    taxes: float
    total: float
    estimated_eta_minutes: int
    distance_km: float
    requires_high_value_confirm: bool
    high_value_threshold_inr: float
    safety_checks: Dict[str, Any]
    is_simulated: bool = True
    message: str


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=8, max_length=128)
    high_value_confirmation_token: Optional[str] = Field(default=None, max_length=128)


class HighValueConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=8, max_length=128)
    acknowledge_amount_inr: float = Field(..., gt=0)


class OrderTimelineStep(BaseModel):
    status: OrderStatus
    timestamp: Optional[str] = None
    completed: bool
    active: bool


class OrderResponse(BaseModel):
    simulation_remaining_seconds: int = 0
    simulation_ends_at: Optional[str] = None
    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str
    city: str
    delivery_address: str
    items: List[CartItemDetail]
    subtotal: float
    delivery_fee: float
    taxes: float
    total: float
    estimated_eta_minutes: int
    distance_km: float
    status: OrderStatus
    placed_at: str
    updated_at: str
    cancelled_at: Optional[str] = None
    cancellation_reason: Optional[str] = None
    timeline: List[OrderTimelineStep] = Field(default_factory=list)
    can_cancel: bool = False
    is_simulated: bool = True
    high_value_verified: bool = False
    confirmation_id: Optional[str] = None
    group_order_id: Optional[str] = None


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(default="Cancelled by user", max_length=200)
