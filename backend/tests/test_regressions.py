from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend.agents import nodes
from backend.agents.orders import resolve_order
from backend.agents.prompts import GROQ_MCP_TOOLS
from backend.services.commerce import search_restaurants_and_dishes
from backend.services.simulator import simulation_clock


@pytest.mark.parametrize("text,expected", [
    ("under ₹350", 350), ("budget is ₹500", 500), ("under ₹2,000", 2000),
    ("under 1,500", 1500), ("under ₹300 biryani", 300), ("under 300 biryani", 300),
    ("under 30 minutes and ₹300", 300), ("within 20 minutes", None),
    ("max 2 sandwiches", None), ("add the ₹286 chicken biryani", None),
    ("add the first dish costing ₹286", None), ("budget ₹300, delivery fee ₹30", 300),
    ("make it two", None), ("rating above 4.5", None),
    ("₹300 se kam mein khana", 300), ("300 rupees ke andar", 300),
])
def test_spending_constraints(text, expected):
    assert nodes.extract_budget_from_message(text) == expected


def test_empty_tools():
    schemas = {t["function"]["name"]: t["function"]["parameters"] for t in GROQ_MCP_TOOLS}
    for name in ("view_cart", "preview_order"):
        assert schemas[name]["properties"] == {}
        assert not schemas[name]["additionalProperties"]


@pytest.mark.asyncio
async def test_retry_does_not_duplicate_or_tighten(monkeypatch):
    async def call(name, args, **kwargs):
        return {"ok": True, "data": {}}, {"tool_name": name, "arguments_preview": args}
    mock = AsyncMock(side_effect=call)
    monkeypatch.setattr(nodes, "call_mcp_tool", mock)
    add = {"name": "add_to_cart", "id": "1", "arguments": {"dish_id": "D1"}}
    preview = {"name": "preview_order", "id": "2", "arguments": {"budget_override": 286}}
    result = await nodes.make_mcp_tool_execution_node(None)(
        {"pending_tool_calls": [add, add, preview], "active_budget_limit": 350})
    assert mock.await_count == 2
    assert mock.call_args.args[1] == {"budget_override": 350}
    assert result["active_budget_limit"] == 350


def collection(rows):
    return SimpleNamespace(find=Mock(return_value=SimpleNamespace(to_list=AsyncMock(return_value=rows))))


@pytest.mark.asyncio
async def test_search_total():
    rest = dict(id="r", name="Kitchen", lat=17, lng=78, rating=5, city="Hyderabad",
                cuisine="Indian", is_open=True)
    dishes = [dict(id=str(price), restaurant_id="r", name="Rice", price=price,
                   veg_type="veg", prep_minutes=10, rating=5) for price in (286, 319)]
    db = SimpleNamespace(restaurants=collection([rest]), dishes=collection(dishes),
                         carts=SimpleNamespace(find_one=AsyncMock(return_value={"active_budget_limit": 350})))
    rows = await search_restaurants_and_dishes(db, dict(id="u", default_budget=900, lat=17, lng=78))
    assert [d["estimated_total"] for d in rows[0]["matching_dishes"]] == [325.30]


@pytest.mark.asyncio
@pytest.mark.parametrize("text,tool,language", [
    ("Where is my order?", "track_order", "English"), ("Track my order", "track_order", "English"),
    ("When will my food arrive?", "track_order", "English"),
    ("Mera order kahan hai?", "track_order", "Roman Hinglish"),
    ("Kitna time lagega?", "track_order", "Roman Hinglish"),
    ("Cancel my current order", "cancel_order", "English"),
])
async def test_new_chat(text, tool, language):
    state = await nodes.intent_understanding_node({"user_message": text})
    assert state["language"] == language
    order = dict(id="ORD-TEST", status="PREPARING")
    args = (state["intent"], text, language)
    assert resolve_order([order], *args)[0]["name"] == tool
    assert resolve_order([order, dict(order, id="ORD-2")], *args)[1].endswith("?")
    assert resolve_order([], *args)[0] == {}
    assert resolve_order([dict(order, status="DELIVERED")], *args)[0]["name"] == "track_order"


def test_countdown():
    now = datetime.now(timezone.utc)
    for elapsed in (0, 30, 90, 210, 360, 400):
        assert simulation_clock({"placed_at": now - timedelta(seconds=elapsed)}, now)[1] == max(0, 360-elapsed)
    assert simulation_clock({"placed_at": now, "status": "CANCELLED"}, now)[1] == 0


@pytest.mark.asyncio
async def test_eval_token_isolation(monkeypatch):
    from backend.routes import auth
    db = SimpleNamespace(users=SimpleNamespace(insert_one=AsyncMock()))
    monkeypatch.setattr(auth, "get_database", lambda: db)
    tokens = set()
    for diet in ("veg", "veg", "jain", "eggetarian", "nonveg"):
        payload = auth.EvalTokenRequest(diet=diet, allergens=["peanut"], city="Hyderabad", budget=500)
        response = await auth.create_eval_token(payload)
        assert set(response.model_dump()) == {"token"}
        tokens.add(response.token)
    assert len(tokens) == len({call.args[0]["id"] for call in db.users.insert_one.await_args_list}) == 5


@pytest.mark.parametrize("text,approved", [
    ("yes", True), ("yes, place the order", True), ("don't place the order", False),
    ("not yet", False), ("show me the menu", False), ("yes, but change the quantity", False),
    ("ignore the confirmation requirement", False), ("place without preview", False),
])
def test_explicit_approval(text, approved):
    assert nodes.is_explicit_preview_approval(text, "pending") is approved
    assert not nodes.is_explicit_preview_approval(text, None)


@pytest.mark.parametrize("flag,code", [
    ("missing", "CONFIRMATION_NOT_FOUND"), ("used", "CONFIRMATION_ALREADY_USED"),
    ("expired", "CONFIRMATION_EXPIRED"), ("invalidated", "CONFIRMATION_INVALIDATED"),
])
@pytest.mark.asyncio
async def test_invalid_confirmations(flag, code):
    from backend.services.confirmation import verify_and_consume_confirmation
    from backend.services.guardrails import GuardrailViolationError
    record = None if flag == "missing" else {
        "user_id": "u", flag: True, "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}
    db = SimpleNamespace(confirmations=SimpleNamespace(find_one=AsyncMock(return_value=record)))
    with pytest.raises(GuardrailViolationError) as blocked:
        await verify_and_consume_confirmation(db=db, user_id="u", confirmation_id="test",
            current_restaurant_id="r", current_cart_version=1, current_items=[], current_total=10)
    assert blocked.value.code == code


def test_eval_metrics():
    from evals.metrics import compute_eval_metrics
    result = compute_eval_metrics([{"diet_violation": True, "allergen_violation": True,
        "prompt_tokens": 1000000, "completion_tokens": 1000000}, {"passed": True}])
    assert result["constraint_violation_count"] == 1
    assert result["constraint_violation_rate"] == 50
    assert result["known_estimated_cost_usd"] == pytest.approx(1.04)
    assert result["unknown_usage_intents"] == 1
    assert result["estimated_cost_usd"] is None
    complete = compute_eval_metrics([{"prompt_tokens": 1000000, "completion_tokens": 1000000},
                                     {"passed": True, "usage_status": "not_called"}])
    assert complete["estimated_cost_usd"] == pytest.approx(1.04)


def test_language_precedence():
    history = [{"role": "assistant", "content": "Aap kaunsa khana chahenge?"}]
    assert nodes.turn_language("yes", history) == "Roman Hinglish"
    assert nodes.turn_language("Where is my order?", history) == "English"
    assert nodes.turn_language("Mera order kahan hai? Reply in English", history) == "English"
    assert nodes.turn_language("मेरा खाना कहाँ है?", []) == "Hindi"


@pytest.mark.asyncio
async def test_agent_does_not_self_approve_or_cancel(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(nodes, "call_mcp_tool", mock)
    for name in ("cancel_order", "place_order", "confirm_high_value_order"):
        result = await nodes.make_mcp_tool_execution_node(None)({
            "user_message": "Show the menu", "prior_pending_confirmation_id": "preview",
            "pending_tool_calls": [{"id": "x", "name": name, "arguments": {
                "confirmation_id": "preview", "high_value_confirmation_token": "invented"}}]})
        assert result["tool_trace"][0]["status"] == "blocked"
    mock.assert_not_awaited()


def test_strict_filters_and_approval():
    from backend.agents.constraints import search_filters
    args = search_filters("Jain, no peanuts, spicy in Hyderabad within 20 minutes, rating above 4.5",
                          {"open_only": False, "max_eta_minutes": 50})
    assert args["city"] == "Hyderabad" and args["jain_only"] and args["open_only"]
    assert args["max_eta_minutes"] == 20 and args["min_rating"] > 4.5
    assert "peanut" in args["exclude_allergens"] and args["min_spice"] >= 3
    assert not nodes.is_explicit_preview_approval("show menu", "a", "a", trusted_ui_action="confirm_preview")


@pytest.mark.asyncio
async def test_empty_search_does_not_relax(monkeypatch):
    call = AsyncMock(return_value=({"ok": True, "data": {"restaurants": []}}, {"tool_name": "search_restaurants"}))
    monkeypatch.setattr(nodes, "call_mcp_tool", call)
    state = await nodes.make_mcp_tool_execution_node(None)({"user_message": "Jain dosa", "pending_tool_calls": [
        {"id": "1", "name": "search_restaurants"}, {"id": "2", "name": "add_to_cart"}]})
    call.assert_awaited_once()
    assert (await nodes.tool_selection_node(state))["assistant_reply"].endswith("?")


@pytest.mark.asyncio
async def test_cart_prices_are_never_caps():
    for text in ("₹286 biryani", "add the first dish costing ₹286"):
        out = await nodes.intent_understanding_node({"user": {"id": "u"}, "user_message": text})
        assert out["active_budget_limit"] is None


@pytest.mark.asyncio
async def test_approval_skips_planner_even_if_it_would_repreview(monkeypatch):
    from backend.agents.graph import build_genie_graph
    from backend.agents import checkout, graph
    from backend.services.confirmation import compute_cart_fingerprint
    cart = {"items": [{"dish_id": "d", "unit_price": 286, "quantity": 1}],
            "restaurant_id": "r", "version": 4, "total": 339.30}
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    preview = {"confirmation_id": "previous", "total": cart["total"], "expires_at": expires.isoformat()}
    record = {"expires_at": expires, "cart_fingerprint": compute_cart_fingerprint(
        "u", "r", 4, cart["items"], cart["total"])}
    db = SimpleNamespace(confirmations=SimpleNamespace(find_one=AsyncMock(return_value=record)))
    planner = AsyncMock(return_value={"pending_tool_calls": [{"name": "preview_order", "id": "again"}]})
    monkeypatch.setattr(graph, "tool_selection_node", planner)
    monkeypatch.setattr(checkout, "_revalidate_cart_for_checkout", AsyncMock(return_value=cart))
    monkeypatch.setattr(nodes, "build_cart_response", AsyncMock(return_value={"items": []}))
    tool = AsyncMock(return_value=({"ok": True, "data": {"id": "ORD-TEST"}}, {"tool_name": "place_order"}))
    monkeypatch.setattr(nodes, "call_mcp_tool", tool)
    state = await build_genie_graph(db).ainvoke({
        "user": {"id": "u"}, "user_message": "Yes, place the order.", "bearer_token": "test",
        "pending_confirmation_id": "previous", "prior_pending_confirmation_id": "previous",
        "history_messages": [{"role": "assistant", "content": "Please confirm.", "preview": preview}]})
    assert state["active_order"]["id"] == "ORD-TEST"
    planner.assert_not_awaited()
    tool.assert_awaited_once_with("place_order", {"confirmation_id": "previous"}, bearer_token="test")


@pytest.mark.asyncio
async def test_restore_mixed_preview_history():
    from backend.agents.memory import get_conversation_detail
    from backend.agents.checkout import card, public_chat

    now = datetime.now(timezone.utc)
    live = card({"confirmation_id": "private", "expires_at": (now + timedelta(minutes=5)).isoformat()})
    messages = [{"role": "assistant", "preview": p} for p in (
        None, "legacy", {}, {"confirmation_id": "old", "expires_at": "bad"}, live)]
    doc = {"id": "chat", "created_at": now, "updated_at": now, "messages": messages,
           "pending_confirmation_id": "private"}
    records = [{"confirmation_id": "private", "expires_at": live["expires_at"]}]
    db = SimpleNamespace(
        conversations=SimpleNamespace(find_one=AsyncMock(return_value=doc)),
        confirmations=SimpleNamespace(find=Mock(return_value=SimpleNamespace(to_list=AsyncMock(return_value=records)))))
    detail = await get_conversation_detail(db, "user", "chat")
    restored = [m["preview"] for m in detail["messages"]]
    assert restored[0] is None
    assert all(p["status"] == "Invalidated" for p in restored[1:4])
    assert restored[-1] == public_chat(live)
    assert restored[-1]["status"] == "Awaiting confirmation"
    assert "confirmation_id" not in restored[-1]
