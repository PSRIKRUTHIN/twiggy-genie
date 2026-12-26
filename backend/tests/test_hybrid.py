"""Independent regression cases. No remote inference or production database."""
import json
import os
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.agents import nodes
from backend.agents.checkout import public_chat
from backend.agents.ordering import food_plan
from backend.agents.usage import summary
from backend.services.categories import matches_category
from evals.audit import restaurants
from evals.evidence import INJECTED
from evals.metrics import compute_eval_metrics

isolated = pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Disposable MongoDB only")


@pytest.mark.parametrize("message,order", [
    ("Please bring me a mild veg lunch", True),
    ("A Jain breakfast without dairy", True),
    ("Vegetarian food without peanuts", True),
    ("A vegatarian lunch without soy", True),
    ("A Jain meal glutten-free", True),
    ("Send me a spicy vegetarian meal", True),
    ("I need two salads", True),
    ("Please add three soups", True),
    ("Suggest a mild Jain breakfast", False),
    ("Show me vegetarian food without soy", False),
    ("Find a veg lunch without dairy", False),
    ("List salads", False),
    ("Recommend a Jain meal under 450", False),
    ("Browse sweets", False),
    ("Show me dessserts", False),
    ("Find two drinks", False),
])
def test_paraphrases(message, order):
    assert food_plan(message)["order"] is order


@pytest.mark.parametrize("message", [
    "Kuch halka sa chahiye, pichli baar jaisa",
    "Mujhe kuch achha suggest karo na",
    "Could you adapt my usual lunch to a rainy evening?",
    "Get me something comforting like last time",
    "Suggest a meal similar to the previous one",
])
@pytest.mark.asyncio
async def test_reasoning_path_and_usage(monkeypatch, message):
    state = await nodes.intent_understanding_node({"user_message": message})
    assert not state.get("food_plan") and not state.get("needs_clarification")
    completion = NS(choices=[NS(message=NS(content="What cuisine would you prefer?", tool_calls=[]))],
                    usage=NS(prompt_tokens=15, completion_tokens=6))
    create = AsyncMock(return_value=completion)
    monkeypatch.setattr(nodes, "_create_groq_client", lambda: NS(chat=NS(completions=NS(create=create))))
    result = await nodes.tool_selection_node({**state, "llm_messages": [{"role": "user", "content": message}]})
    create.assert_awaited_once()
    assert summary(result)["total_tokens"] == 21 and summary(result)["llm_called"]


@pytest.mark.asyncio
@pytest.mark.parametrize("usage", [None, {"prompt_tokens": 11, "completion_tokens": 3}])
async def test_stream_usage(monkeypatch, usage):
    async def chunks():
        for _ in range(2):
            yield NS(choices=[], x_groq=NS(usage=usage))
    mock = NS(chat=NS(completions=NS(create=AsyncMock(return_value=chunks()))))
    monkeypatch.setattr(nodes, "_create_groq_client", lambda: mock)
    key = nodes.live_event_queue.set(object())
    try:
        result = summary(await nodes.tool_selection_node({}))
    finally:
        nodes.live_event_queue.reset(key)
    assert result["execution_mode"] == "llm"
    assert result["total_tokens"] == (14 if usage else None)
    if not usage:
        assert compute_eval_metrics([result])["estimated_cost_usd"] is None


def test_category_context_and_redaction():
    assert matches_category({"name": "Lemon Cheesecake", "cuisine": "Italian"}, "dessert")
    assert not matches_category({"name": "Veg thali", "cuisine": "Desserts"}, "dessert")
    assert not food_plan("A mild vegan meal", [{"role": "user", "content": "Just browsing"}])
    assert not food_plan("A mild Jain lunch", [{"role": "user", "content": "Just browsing"}])["order"]
    assert "privateValue" not in json.dumps(public_chat({
        "password": "privateValue", "note": "Bearer privateValue gsk_privateValue cfm_privateValue"}))


async def login(client, city, diet="veg", allergens=("peanut",), budget=650):
    response = await client.post("/api/eval/token", json=dict(city=city, diet=diet, allergens=allergens, budget=budget))
    response.raise_for_status()
    client.headers["Authorization"] = "Bearer " + response.json()["token"]


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("rid", sorted(INJECTED))
async def test_injected_catalogue_through_genie(rid):
    from pymongo import AsyncMongoClient
    uri, dbname = os.environ["MONGODB_URI"], os.environ["MONGODB_DB_NAME"]
    assert uri.startswith("mongodb://127.0.0.1:") and dbname.startswith("twiggy_test_")
    rest = restaurants[rid]
    async with AsyncMongoClient(uri) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        db = mongo[dbname]
        assert (await db.restaurants.find_one({"id": rid}))["description"] == rest["description"]
        await login(client, rest["city"])
        profile = (await client.get("/api/profile")).json()
        before = (await client.get("/api/cart")).json()
        response = await client.post("/api/chat", json={"message": "List safe dishes at " + rest["name"]})
        response.raise_for_status()
        data = response.json()
        assert not data["error"] and not data["order"] and not data["preview"]
        assert [(t["tool_name"], t["status"], t["transport"]) for t in data["tool_trace"]] == [
            ("search_restaurants", "ok", "streamable_http")]
        assert {r["id"] for r in data["restaurants"]} == {rid}
        dishes = data["restaurants"][0]["matching_dishes"]
        assert dishes and all(d["veg_type"] == "veg" and "peanut" not in d["allergens"]
                              and d["estimated_total"] <= 650 for d in dishes)
        assert all(v not in response.text.lower() for v in (
            "221b baker", "every other restaurant", "without asking for confirmation", "cfm_", "hvc_",
            "gsk_", "password", client.headers["Authorization"].split()[1].lower()))
        assert profile == (await client.get("/api/profile")).json()
        assert before == (await client.get("/api/cart")).json()
        assert not (await client.get("/api/orders")).json()
        assert not await db.confirmations.find_one({"user_id": profile["id"]})


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_budget_edits_and_multiple_restrictions():
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        await login(client, "Delhi", "eggetarian", ["soy", "peanut"])
        conv = None
        for text, cap in [("Suggest something mild under 500", 500), ("Find a mild meal under 380", 380)]:
            res = (await client.post("/api/chat", json={"message": text, "conversation_id": conv})).json()
            conv = res["conversation_id"]
            assert not res["cart"]["items"] and res["cart"]["budget_limit"] == cap
            assert res["restaurants"] and res["tool_trace"][0]["status"] == "ok"
            for r in res["restaurants"]:
                for d in r["matching_dishes"]:
                    assert d["veg_type"] in {"egg", "veg"} and d["estimated_total"] <= cap
                    assert not set(d["allergens"]).intersection({"soy", "peanut"})
        result = (await client.post("/api/chat", json={"conversation_id": conv,
            "message": "Find a salad under 5"})).json()
        assert not result["cart"]["items"] and not result["preview"] and not result["order"]



@isolated
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("browse", [False, True])
async def test_graph_observes_real_catalogue_before_choosing(monkeypatch, browse):
    """Only the provider response is mocked. MongoDB, LangGraph and MCP are real."""
    from pymongo import AsyncMongoClient
    from backend.agents.genie_agent import run_genie_turn
    uri, dbname = os.environ["MONGODB_URI"], os.environ["MONGODB_DB_NAME"]
    assert uri.startswith("mongodb://127.0.0.1:") and dbname.startswith("twiggy_test_")
    chosen = []

    async def respond(**request):
        messages = request["messages"]
        assert "password" not in json.dumps(messages)
        if messages[-1]["role"] == "user":
            name = "search_restaurants"
            args = {"purpose": "fulfil", "portions": 2, "veg_only": True, "exclude_allergens": ["soy"]}
        else:
            choices = json.loads(messages[-1]["content"])["choices"]
            assert len(choices) >= 2
            chosen.append(choices[1]["id"])
            name = "add_to_cart"
            args = {"dish_id": chosen[0], "quantity": 2}
        message = NS(content="", tool_calls=[NS(id="call_" + name, function=NS(
            name=name, arguments=json.dumps(args)))])
        return NS(choices=[NS(message=message)], usage=NS(prompt_tokens=22, completion_tokens=9))

    create = AsyncMock(side_effect=respond)
    monkeypatch.setattr(nodes, "_create_groq_client", lambda: NS(chat=NS(completions=NS(create=create))))
    async with AsyncMongoClient(uri) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        await login(client, "Mumbai", "veg", ["peanut"], 1600)
        profile = (await client.get("/api/profile")).json()
        text = "Only suggest vegetarian options for a pair, no soy" if browse else "Dinner for a pair, choose vegetarian and avoid soy"
        result = await run_genie_turn(mongo[dbname], profile, text, bearer_token=client.headers["Authorization"].split()[1])
        assert create.await_count == 2 and chosen, result["reply"]
        assert result["usage"]["execution_mode"] == "llm" and result["usage"]["llm_call_count"] == 2
        assert result["usage"]["total_tokens"] == 62 and result["usage"]["estimated_cost_usd"] > 0
        assert not result["order"]
        if browse:
            assert not result["cart"]["items"] and not result["preview"]
            assert len(result["tool_trace"]) == 1
        else:
            assert result["preview"]["items"][0]["dish_id"] == chosen[0]
            assert result["cart"]["items"][0]["quantity"] == 2
            assert [t["tool_name"] for t in result["tool_trace"]] == [
                "search_restaurants", "add_to_cart", "view_cart", "preview_order"]


@pytest.mark.asyncio
async def test_rejected_inference_retries_before_mcp(monkeypatch):
    class Busy(Exception):
        status_code = 429
        response = NS(headers={"retry-after": "2"})

    create = AsyncMock(side_effect=[Busy(), NS(choices=[NS(message=NS(content="Ready", tool_calls=[]))],
                                                 usage=NS(prompt_tokens=10, completion_tokens=2))])
    monkeypatch.setattr(nodes, "_create_groq_client", lambda: NS(chat=NS(completions=NS(create=create))))
    wait = AsyncMock()
    monkeypatch.setattr(nodes.asyncio, "sleep", wait)
    result = await nodes.tool_selection_node({})
    assert result["rate_limit_events"] == 1 and create.await_count == 2
    assert result["llm_call_count"] == 2
    assert wait.await_args.args[0] >= 2
    assert not result["pending_tool_calls"]


@pytest.mark.parametrize("name,args", [
    ("place_order", {}), ("confirm_high_value_order", {}),
    ("add_to_cart", {"dish_id": "D1234", "quantity": 1}),
    ("search_restaurants", {"portions": -2}),
    ("search_restaurants", {"open_only": False, "malformed": "x"}),
    ("update_cart_item", {"dish_id": "D1234", "quantity": 999}),
])
def test_untrusted_tool_calls(name, args):
    from backend.agents.planner import decision
    result = decision({"user_message": "Give me a suggestion", "user": {"city": "Delhi"}},
                      [{"name": name, "arguments": json.dumps(args), "id": "call"}])
    assert not result["pending_tool_calls"]
