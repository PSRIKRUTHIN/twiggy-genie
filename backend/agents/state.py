"""LangGraph state definition for the Twiggy Genie single-agent workflow."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class GenieAgentState(TypedDict, total=False):
    language: str
    resolved_tool: Dict[str, Any]
    no_match: bool
    provider_error: Dict[str, str]
    correction_used: bool
    direct_cart: bool
    displayed: Dict[str, Any]
    completion_checked: bool
    repeat_search: bool
    search_cache: Dict[str, Any]
    retry_wait_ms: float
    selection: Dict[str, Any]
    verify_add: Dict[str, Any]
    fallback_reason: str
    rate_limit_events: int
    food_plan: Optional[Dict[str, Any]]
    search_reason: Optional[str]
    inference_status: Optional[int]
    retry_after: Optional[str]
    user_id: str
    user: Dict[str, Any]
    conversation_id: str
    user_message: str
    # Request-scoped auth token (NEVER persisted to MongoDB or logged)
    bearer_token: str
    # Explicit UI confirmation parameters (never invented by LLM)
    confirmation_status: Optional[str]
    preview_ref: Optional[str]
    acknowledged_total: Optional[float]
    explicit_confirmation_id: Optional[str]
    trusted_ui_action: Optional[str]
    high_value_confirmation_token: Optional[str]
    budget_override: Optional[float]

    # Retrieved context & memory
    history_messages: List[Dict[str, Any]]
    current_cart: Dict[str, Any]
    preference_memory: Dict[str, Any]
    weather_context: Dict[str, Any]
    last_restaurant_id: Optional[str]
    last_dish_ids: List[str]
    last_order_id: Optional[str]
    pending_confirmation_id: Optional[str]
    prior_pending_confirmation_id: Optional[str]

    # Intent routing
    intent: str  # "search" | "cart" | "checkout" | "confirm" | "track" | "cancel" | "clarify" | "general"
    needs_clarification: bool
    clarification_prompt: Optional[str]
    detected_budget: Optional[float]
    active_budget_limit: Optional[float]
    is_hinglish: bool

    # Groq tool-calling loop
    llm_messages: List[Dict[str, Any]]
    pending_tool_calls: List[Dict[str, Any]]
    tool_trace: List[Dict[str, Any]]
    tool_loop_count: int
    max_tool_loops: int

    # Structured artifacts attached to UI response
    restaurants_found: List[Dict[str, Any]]
    order_preview: Optional[Dict[str, Any]]
    active_order: Optional[Dict[str, Any]]
    safety_notices: List[str]
    assistant_reply: str
    streamed_reply_tokens: bool
    error_message: Optional[str]

    # Usage accounting for M6 evaluation metrics
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    model_used: str
    llm_call_count: int
    inference_latency_ms: float
    inference_failed: bool
    usage_unknown: bool
