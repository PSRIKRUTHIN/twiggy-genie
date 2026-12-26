"""Agent chat, streaming trace, and conversation memory schemas."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: Optional[str] = Field(default=None, max_length=64)
    preview_ref: Optional[str] = Field(default=None, min_length=32, max_length=32)
    acknowledged_total: Optional[float] = Field(default=None, gt=0)
    confirmation_id: Optional[str] = Field(default=None, max_length=128)
    trusted_ui_action: Optional[Literal["confirm_preview", "reject_preview"]] = Field(default=None)
    high_value_confirmation_token: Optional[str] = Field(default=None, max_length=128)
    budget_override: Optional[float] = Field(default=None, gt=0, le=100000)


class ToolTraceEntry(BaseModel):
    """Readable tool trace exposed to the UI without private reasoning or secrets."""

    tool_name: str
    status: str  # "ok" | "blocked" | "error"
    duration_ms: int
    summary: str
    arguments_preview: Dict[str, Any] = Field(default_factory=dict)


class ConversationMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str
    timestamp: str
    tool_trace: List[ToolTraceEntry] = Field(default_factory=list)
    preview: Optional[Dict[str, Any]] = None
    order: Optional[Dict[str, Any]] = None


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int


class ConversationDetail(ConversationSummary):
    messages: List[ConversationMessage] = Field(default_factory=list)
    last_restaurant_id: Optional[str] = None
    last_dish_ids: List[str] = Field(default_factory=list)
    last_order_id: Optional[str] = None
