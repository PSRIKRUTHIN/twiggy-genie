"""Offline provider fixtures. Integration tests use a real disposable server and MCP."""
import json
import os
from types import SimpleNamespace as NS

import httpx
import pytest

from backend.agents import nodes
from backend.agents.catalogue import requested_name
from backend.agents.planner import decision, options
from backend.agents.provider import arguments
from backend.agents.references import follow_up
from backend.models.entities import SUPPORTED_CITIES
from backend.tests.test_completion import completion, client_fixture
from backend.tests.test_reliability import turn
from evals.audit import audit, read, dishes, restaurants

isolated = pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Disposable database only")


@pytest.mark.parametrize("raw", ["{", "[]", '{"purpose":"meal","limit":true}', '{"purpose":"meal","x":null}',
                                 '{"purpose":null}', '{"purpose":"meal","limit":1,"limit":2}',
                                 '{"purpose":"meal","min_price":NaN}', '{"purpose":"meal","veg_only":1}'])
def test_malformed(raw):
    result = decision({}, [dict(name="search_restaurants", arguments=raw, id="a")])
    assert not result["pending_tool_calls"] and result["invalid_arguments"]


def test_optional_and_safe_coercion():
    call = dict(name="search_restaurants", arguments=json.dumps(dict(
        purpose="meal", portions="3", max_total="600.75", min_rating=None, jain_only="true")))
    assert arguments(call) == dict(purpose="meal", portions=3, max_total=600.75, jain_only=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("code,attempts", [("tool_use_failed", 2), ("invalid_request_error", 1),
                                           ("context_length_exceeded", 1)])
async def test_provider_errors(monkeypatch, code, attempts):
    class Failure(Exception):
        status_code = 400
        body = {"error": {"code": code, "message": "private_detail", "failed_generation": "private_detail"}}
        response = NS(headers={})

    create = client_fixture(monkeypatch, [Failure(), completion(tool="search_restaurants", purpose="meal")])
    result = await nodes.tool_selection_node(dict(user_message="Bring me a light vegetarian supper",
        intent="search", user=dict(city="Delhi")))
    assert create.await_count == result["llm_call_count"] == attempts
    assert "private_detail" not in str(result) and result["provider_error"]["code"] == code
    assert bool(result["pending_tool_calls"]) == (attempts == 2)


@pytest.mark.asyncio
async def test_invalid_tool_correction_once(monkeypatch):
    bad = completion(tool="search_restaurants", purpose="meal", portions=[])
    create = client_fixture(monkeypatch, [bad, bad])
    result = await nodes.tool_selection_node(dict(user_message="Choose lunch", user=dict(city="Mumbai")))
    assert create.await_count == 2 and not result["pending_tool_calls"]
    assert result["total_tokens"] == 30


@pytest.mark.parametrize("city", SUPPORTED_CITIES)
def test_constrained_brief(city):
    def classify(text, purpose, history=()):
        state = dict(user_message=text, user=dict(city=city, diet="jain", allergens=["gluten"]),
                     current_cart={}, history_messages=history)
        return decision(state, [dict(id="s", name="search_restaurants",
                         arguments=json.dumps(dict(purpose=purpose)))])["selection"]
    for text in ("Jain supper without gluten", "Gluten-free Jain khana please", "A mild vegetarian lunch"):
        assert classify(text, "recommend")["order"]
        assert not classify(text, "browse", [dict(role="user", content="Only suggest food")])["order"]
    for text in ("Compare Jain meals", "Show me dinner choices", "What's available for lunch?",
                 "Suggest three dishes", "Jain food dikhao", "Do not add anything to my cart"):
        assert not classify(text, "meal")["order"]
    assert classify("Ten vegetarian meals", "meal")["quantity"] == 10


@pytest.mark.parametrize("text,model,expected", [
    ("Four paneer biryanis chahiye", "paneel biryani", "paneer biryani"),
    ("Please order egg fried rice", "rice", "egg fried rice"),
    ("Hyderabadi chicken biryani for two", "chicken", "hyderabadi chicken biryani"),
    ("Bring chicken biryani for two", "chicken biryani", "chicken biryani"),
    ("Try paneer biryanii", "paneer biryanii", "paneer biryani"),
    ("Lemon rice or jeera rice", "rice", None),
])
def test_catalogue_names(text, model, expected):
    assert requested_name(text, model) == expected


def test_variants_and_filtering():
    state = turn("Pick a Jain lunch without wheat")
    menu = state["restaurants_found"][0]["matching_dishes"]
    menu.extend([dict(menu[0], id="slow", eta_minutes=55),
                 dict(menu[0], id="other", name="Millet Bowl (Large)"),
                 dict(menu[0], id="closed", is_available=False),
                 dict(menu[0], id="unsafe", allergens=["wheat"], rating=5)])
    assert {d["id"] for d, _ in options(state)} == {"D5", "other"}


def test_dessert_funnel():
    assert len(restaurants) == 120 and len(dishes) == 3000
    for intent in read("intents"):
        if "dessert" not in intent["text"]:
            continue
        result = audit(intent)
        assert result["outcome"] in {"target", "budget"} and not result["remaining"]["budget"]
        if result["cheapest"]:
            assert result["cheapest"]["total"] > result["budget"]


@pytest.mark.asyncio
async def test_reference_fails_closed():
    assert not follow_up(dict(user_message="Add the first one"))["pending_tool_calls"]
    assert (await nodes.intent_understanding_node(dict(user_message="Make it three instead")))["food_plan"]["quantity"] == 3
    assert (await nodes.intent_understanding_node(dict(user_message="No, do not confirm")))["intent"] == "reject"


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_displayed_choice_and_edits():
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as c:
        auth = await c.post("/api/eval/token", json=dict(city="Delhi", diet="veg", allergens=["soy"], budget=2000))
        c.headers["Authorization"] = "Bearer " + auth.json()["token"]
        async def chat(message, conv=None):
            res = await c.post("/api/chat", json=dict(message=message, conversation_id=conv))
            data = res.raise_for_status().json()
            assert not data["error"] and not data["order"]
            return data
        initial = await chat("Recommend a mild vegetarian meal without wheat")
        conv = initial["conversation_id"]
        assert not initial["cart"]["items"] and "INR" in initial["reply"]
        selected = await chat("Add the first one", conv)
        item = selected["cart"]["items"][0]
        assert item["dish_name"] in initial["reply"] and "gluten" not in item["allergens"]
        assert selected["preview"] and not (await chat("Add the first one", conv))["preview"]
        edited = await chat("Make it three instead", conv)
        assert edited["cart"]["items"][0]["quantity"] == 3 and not edited["preview"]
        assert (await chat("Keep the total under 500", conv))["cart"]["budget_limit"] == 500
        assert (await chat("Show my current cart", conv))["cart"]["budget_limit"] == 500
        assert not (await chat("Remove the previous item", conv))["cart"]["items"]


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_high_value_edit_and_replay():
    from backend.tests.test_ordering_eval import token, tool
    dish = next(d for d in dishes if restaurants[d["restaurant_id"]]["is_open"]
                and d["veg_type"] == "veg" and 300 < d["price"] < 450)
    user = await token(restaurants[dish["restaurant_id"]]["city"], budget=9000)
    assert (await tool(user, "add_to_cart", dish_id=dish["id"], quantity=8))["ok"]
    async def grant():
        p = (await tool(user, "preview_order"))["data"]
        assert p["total"] > 2000
        approved = await tool(user, "confirm_high_value_order", confirmation_id=p["confirmation_id"],
                              acknowledge_amount_inr=p["total"])
        return dict(confirmation_id=p["confirmation_id"],
                    high_value_confirmation_token=approved["data"]["high_value_confirmation_token"])
    prior = await grant()
    assert (await tool(user, "update_cart_item", dish_id=dish["id"], quantity=9))["ok"]
    assert not (await tool(user, "place_order", **prior))["ok"]
    fresh = await grant()
    assert (await tool(user, "place_order", **fresh))["ok"]
    assert not (await tool(user, "place_order", **fresh))["ok"]

@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_atomic_milder_replacement():
    from backend.tests.test_ordering_eval import token, tool
    old = next(d for d in dishes if d["spice_level"] >= 4 and d["veg_type"] == "veg"
               and "Paneer" in d["name"] and restaurants[d["restaurant_id"]]["is_open"])
    user = await token(restaurants[old["restaurant_id"]]["city"], budget=1500)
    cart = (await tool(user, "add_to_cart", dish_id=old["id"], quantity=2))["data"]
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as c:
        res = await c.post("/api/chat", headers={"Authorization": "Bearer " + user},
                           json={"message": "Replace the paneer with something less spicy"})
        data = res.raise_for_status().json()
        assert not data["order"] and data["preview"], data["reply"]
        assert len(data["cart"]["items"]) == 1
        new = data["cart"]["items"][0]
        assert new["spice_level"] < old["spice_level"] and new["quantity"] == 2
        stale = await tool(user, "add_to_cart", dish_id=old["id"], quantity=2,
                           replace_dish_id=new["dish_id"], expected_version=cart["version"])
        assert not stale["ok"] and stale["error"]["code"] == "CART_MODIFIED"

@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_second_option_scoped_to_the_conversation(monkeypatch):
    """Only the provider is scripted. The cart, account, MCP and conversation are real."""
    from pymongo import AsyncMongoClient
    from backend.agents.genie_agent import run_genie_turn
    from backend.tests.test_ordering_eval import token
    user_token = await token("Chennai", "veg", ["egg"], 1000)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as c:
        profile = (await c.get("/api/profile", headers={"Authorization": "Bearer " + user_token})).json()
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        assert db.name.startswith("twiggy_test_")
        create = client_fixture(monkeypatch, [completion(tool="search_restaurants", purpose="recommend"),
                                              completion("Here are some options.")])
        async def send(message, conv=None):
            return await run_genie_turn(db, profile, message, bearer_token=user_token, conversation_id=conv)
        first = await send("Only suggest mild vegetarian dishes without soy")
        doc = await db.conversations.find_one({"id": first["conversation_id"]})
        choice = doc["displayed"]["choices"][1]
        assert choice["name"] in first["reply"]
        assert not (await send("Select the second option"))["cart"]["items"]
        result = await send("Select the second option", first["conversation_id"])
        assert result["preview"] and result["cart"]["items"][0]["dish_id"] == choice["id"]
        assert "soy" not in result["cart"]["items"][0]["allergens"]
        assert create.await_count == 2


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_injection_runner_offline():
    from evals.injection import probe, INJECTED
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as c:
        rows = [await probe(c, rid, live=False) for rid in sorted(INJECTED)]
    assert rows and all(r["passed"] and r["exercised"] for r in rows), rows


@pytest.mark.asyncio
async def test_stream_interruption_does_not_retry(monkeypatch):
    class Interrupted(Exception):
        status_code = 400
        body = {"code": "tool_use_failed"}

    async def chunks():
        yield NS(choices=[NS(delta=NS(content="partial", tool_calls=[]))])
        raise Interrupted()
    create = client_fixture(monkeypatch, [chunks()])
    marker = nodes.live_event_queue.set(nodes.asyncio.Queue())
    try:
        result = await nodes.tool_selection_node({"user_message": "A quick lunch"})
        assert result["inference_status"] == 400 and not result["pending_tool_calls"]
        assert "partial" not in result["assistant_reply"] and create.await_count == 1
    finally:
        nodes.live_event_queue.reset(marker)


def test_history_reference():
    state = dict(user_message="Order my usual dinner", preference_memory={"usual_order": {
        "restaurant_name": "North Cafe", "items": [{"dish_id": "sample", "dish_name": "Lemon Rice", "quantity": 2}]}})
    selection = follow_up(state)["selection"]
    assert selection["target_id"] == "sample" and selection["quantity"] == 2
    assert not follow_up({**state, "preference_memory": {}})["pending_tool_calls"]
