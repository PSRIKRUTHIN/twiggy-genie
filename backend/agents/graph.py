"""Compiled LangGraph single-agent workflow for Twiggy Genie."""

from __future__ import annotations

from langgraph.graph import END, StateGraph
from pymongo.asynchronous.database import AsyncDatabase

from backend.agents.checkout import make_checkout_node
from backend.agents.nodes import (
    clarification_node,
    hitl_confirmation_node,
    intent_understanding_node,
    make_cart_preview_node,
    make_context_retrieval_node,
    make_mcp_tool_execution_node,
    order_management_node,
    response_generation_node,
    safety_validation_node,
    tool_selection_node,
)
from backend.agents.state import GenieAgentState


def _route_after_intent(state: GenieAgentState) -> str:
    if state.get("needs_clarification"):
        return "clarification"
    return "tool_selection"


def _route_after_tool_selection(state: GenieAgentState) -> str:
    if state.get("error_message"):
        return "response_generation"
    calls = state.get("pending_tool_calls") or []
    loops = int(state.get("tool_loop_count", 0))
    max_loops = int(state.get("max_tool_loops", 6))
    if calls and loops < max_loops:
        return "mcp_tool_execution"
    return "cart_preview"


def build_genie_graph(db: AsyncDatabase):
    """Build and compile the Twiggy Genie LangGraph workflow."""
    graph = StateGraph(GenieAgentState)

    graph.add_node("intent_understanding", intent_understanding_node)
    graph.add_node("context_retrieval", make_context_retrieval_node(db))
    graph.add_node("clarification", clarification_node)
    graph.add_node("tool_selection", tool_selection_node)
    execute = make_mcp_tool_execution_node(db)
    graph.add_node("mcp_tool_execution", execute)
    graph.add_node("checkout", make_checkout_node(db, execute))
    graph.add_node("safety_validation", safety_validation_node)
    graph.add_node("cart_preview", make_cart_preview_node(db))
    graph.add_node("hitl_confirmation", hitl_confirmation_node)
    graph.add_node("order_management", order_management_node)
    graph.add_node("response_generation", response_generation_node)

    graph.set_entry_point("intent_understanding")
    graph.add_conditional_edges(
        "intent_understanding",
        lambda state: "checkout" if state["intent"] in {"confirm", "reject", "preview", "revise"} else "context_retrieval",
        {"checkout": "checkout", "context_retrieval": "context_retrieval"},
    )
    graph.add_edge("checkout", "cart_preview")
    graph.add_conditional_edges(
        "context_retrieval",
        _route_after_intent,
        {
            "clarification": "clarification",
            "tool_selection": "tool_selection",
        },
    )
    graph.add_edge("clarification", "response_generation")
    graph.add_conditional_edges(
        "tool_selection",
        _route_after_tool_selection,
        {
            "mcp_tool_execution": "mcp_tool_execution",
            "cart_preview": "cart_preview",
            "response_generation": "response_generation",
        },
    )
    graph.add_edge("mcp_tool_execution", "safety_validation")
    graph.add_edge("safety_validation", "tool_selection")
    graph.add_edge("cart_preview", "hitl_confirmation")
    graph.add_edge("hitl_confirmation", "order_management")
    graph.add_edge("order_management", "response_generation")
    graph.add_edge("response_generation", END)

    return graph.compile()
