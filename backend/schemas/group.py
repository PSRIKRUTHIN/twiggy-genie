"""Group ordering schemas with share codes and per-participant safety tracking."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.models.entities import DietType


class GroupOrderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(..., min_length=2, max_length=80)
    restaurant_id: str = Field(..., min_length=1, max_length=32)


class GroupOrderJoinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    share_code: str = Field(..., min_length=4, max_length=24)


class GroupOrderAddItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(..., ge=1, le=25)


class GroupItemEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(ge=0, le=25, strict=True)


class GroupParticipantItem(BaseModel):
    dish_id: str
    dish_name: str
    unit_price: float
    quantity: int
    line_total: float
    veg_type: str
    jain_friendly: bool
    allergens: List[str]


class GroupParticipantSummary(BaseModel):
    user_id: str
    name: str
    diet: DietType
    allergens: List[str]
    items: List[GroupParticipantItem] = Field(default_factory=list)
    subtotal: float = 0.0
    delivery_share: float = 0.0
    gst_share: float = 0.0
    payable: float = 0.0
    safety_warnings: List[str] = Field(default_factory=list)


class GroupOrderResponse(BaseModel):
    id: str
    share_code: str
    title: str
    owner_id: str
    owner_name: str
    restaurant_id: str
    restaurant_name: str
    city: str
    status: str  # "OPEN" | "FINALIZED" | "CANCELLED"
    participants: List[GroupParticipantSummary] = Field(default_factory=list)
    combined_subtotal: float = 0.0
    delivery_fee: float = 0.0
    taxes: float = 0.0
    combined_total: float = 0.0
    requires_high_value_confirm: bool = False
    final_order_id: Optional[str] = None
    created_at: str
    updated_at: str
    is_simulated: bool = True


class GroupHighValueConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acknowledge_amount_inr: float = Field(..., gt=0)


class GroupFinalizeRequest(BaseModel):
    confirmation_id: str = Field(min_length=16, max_length=128)
    model_config = ConfigDict(extra="forbid")

    high_value_confirmation_token: Optional[str] = Field(default=None, max_length=128)
