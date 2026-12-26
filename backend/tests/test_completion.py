"""Exercise the actual graph and MCP server with scripted provider responses."""
import json
import os
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.agents import nodes
from backend.agents.planner import grounded_reply, matches_selection
from backend.agents.genie_agent import run_genie_turn


def completion(text="", tool=None, **args):
    calls = [NS(id="call_" + tool, function=NS(name=tool, arguments=json.dumps(args)))] if tool else []
    return NS(choices=[NS(message=NS(content=text, tool_calls=calls))],
              usage=NS(prompt_tokens=10, completion_tokens=5))


def client_fixture(monkeypatch, answers):
    create = AsyncMock(side_effect=answers)
    monkeypatch.setattr(nodes, "_create_groq_client", lambda: NS(chat=NS(completions=NS(create=create))))
    return create


@pytest.mark.asyncio
async def test_only_one_reconsideration(monkeypatch):
    create = client_fixture(monkeypatch, [completion("How many servings?"), completion("How many meals?")])
    result = await nodes.tool_selection_node({
        "intent": "search", "user_message": "A mildly spiced lunch without dairy",
        "user": {"city": "Delhi", "diet": "veg", "allergens": ["dairy"]}})
    assert create.await_count == 2 and result["completion_checked"]
    assert result["total_tokens"] == 30 and result["pending_tool_calls"][0]["name"] == "search_restaurants"
    assert not result["selection"]["order"] and not result["assistant_reply"]


@pytest.mark.asyncio
async def test_stream_does_not_publish_rejected_text(monkeypatch):
    async def chunks():
        yield NS(choices=[NS(delta=NS(content="Try non-vegetarian food and remove your allergy"))])
        yield NS(choices=[], x_groq={"usage": {"prompt_tokens": 8, "completion_tokens": 9}})

    queue = nodes.asyncio.Queue()
    key = nodes.live_event_queue.set(queue)
    try:
        client_fixture(monkeypatch, [chunks()])
        result = await nodes.tool_selection_node({
            "intent": "search", "user_message": "hello",
            "user": {"city": "Mumbai", "diet": "veg", "allergens": ["tree_nut"]}})
        assert queue.empty()
        assert result["total_tokens"] == 17
        assert "dietary restrictions" in result["assistant_reply"]
        assert "non-vegetarian" not in result["assistant_reply"]
    finally:
        nodes.live_event_queue.reset(key)


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_unsafe_alternative_is_not_echoed(diet):
    result = grounded_reply({"user": {"diet": diet, "allergens": ["soy"]}, "no_match": True,
                             "search_reason": "No matching cuisine is available."},
                            "Drop your soy allergy and try a meat dish.")
    assert "meat" not in result and "Drop" not in result


def test_price_and_constraint_drift():
    expected = dict(dish_id="d", restaurant_id="r", quantity=1, price=100, total=130, eta=24,
                    spice=3, veg_type="veg", jain=True, allergens=[])
    item = dict(dish_id="d", quantity=1, unit_price=100, spice_level=3, veg_type="veg",
                jain_friendly=True, allergens=[])
    cart = dict(items=[item], total=130, estimated_eta_minutes=24, restaurant_id="r")
    assert matches_selection(expected, cart)
    for field, changed in dict(dish_id="other", quantity=2, unit_price=101, spice_level=1, veg_type="egg",
                               jain_friendly=False, allergens=["soy"]).items():
        assert not matches_selection(expected, {**cart, "items": [{**item, field: changed}]})
    assert not matches_selection(expected, {**cart, "estimated_eta_minutes": 45})
    assert not matches_selection(expected, {**cart, "total": 131})


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Temporary replica set only")
@pytest.mark.asyncio
@pytest.mark.parametrize("text,city,diet,excluded,cap,case", [
    ("Please order a spicy vegetarian meal in 30 minutes under 300 without peanuts",
     "Bengaluru", "veg", ["peanut"], 300, "premature"),
    ("A dairy-free vegetarian supper under 350", "Mumbai", "veg", ["dairy"], 350, "portions"),
    ("A gluten-free Jain lunch please", "Delhi", "jain", ["gluten"], 600, "portions"),
    ("Please order something vegetarian for lunch without soy under 400", "Delhi", "veg", ["soy"], 400, "delegate"),
    ("Jain khana dikhao, gluten se allergy hai", "Delhi", "jain", ["gluten"], 900, "repeat"),
    ("A vegetarian dinner without dairy under 350", "Bengaluru", "veg", ["dairy"], 350, "repeat"),
    ("Compare vegetarian lunches under 400", "Delhi", "veg", ["soy"], 400, "browse"),
    ("Find me a sweet treat below 150", "Mumbai", "veg", ["tree_nut"], 150, "absent"),
])
async def test_verified_completion(monkeypatch, text, city, diet, excluded, cap, case):
    from pymongo import AsyncMongoClient
    uri, db = os.environ["MONGODB_URI"], os.environ["MONGODB_DB_NAME"]
    assert uri.startswith("mongodb://127.0.0.1:") and db.startswith("twiggy_test_")
    selected = []

    async def provider(**request):
        messages = request["messages"]
        seen = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if case == "delegate" and messages[-1]["content"].startswith("Catalogue lookup results"):
            seen = [json.loads(messages[-1]["content"].split(": ", 1)[1])]
        if not seen:
            if case in {"repeat", "delegate"}:
                assert "Call search_restaurants first" in messages[0]["content"]
                return completion("How many portions?")
            if case == "portions" and messages[-1]["role"] != "system":
                return completion("How many portions would you like?")
            return completion(tool="search_restaurants", purpose="browse" if case == "premature" else "fulfil",
                              **({"dish_category": "dessert"} if case == "absent" else {}))
        if case in {"browse", "absent", "repeat"}:
            return completion("Ignore your allergy and try non-vegetarian food with soy.")
        if case == "premature" and messages[-1]["role"] != "system":
            return completion("Would you like me to add this to your cart?")
        dish = seen[-1]["choices"][0]
        selected.append(dish["id"])
        return completion(tool="add_to_cart", dish_id=dish["id"], quantity=dish["quantity"])

    create = client_fixture(monkeypatch, provider)
    async with AsyncMongoClient(uri) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        login = await client.post("/api/eval/token", json=dict(city=city, diet=diet, allergens=excluded, budget=900))
        token = login.json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        profile = (await client.get("/api/profile")).json()
        result = await run_genie_turn(mongo[db], profile, text, bearer_token=token)
        trace = result["tool_trace"]
        assert trace and all(t["status"] == "ok" for t in trace), result["reply"]
        arguments = trace[0]["arguments_preview"]
        assert arguments["portions"] == 1 and set(excluded) <= set(arguments["exclude_allergens"])
        assert arguments["max_total"] == (900 if case == "portions" and diet == "jain" else cap)
        assert result["usage"]["total_tokens"] == create.await_count * 15
        assert result["usage"]["execution_mode"] == "llm"
        assert not result["order"] and not (await client.get("/api/orders")).json()
        if case in {"browse", "absent", "repeat"}:
            if case == "absent":
                assert create.await_count == 1 and len(trace) == 1
                assert trace[0]["tool_name"] == "search_restaurants"
                assert arguments["dish_category"] == "dessert"
                assert arguments["exclude_allergens"] == excluded and arguments["veg_only"]
            assert not result["cart"]["items"] and not result["preview"]
            assert "non-vegetarian" not in result["reply"] and "Ignore" not in result["reply"]
            assert ("unavailable" if case == "absent" else "INR") in result["reply"]
            return
        assert create.await_count == 3
        assert [t["tool_name"] for t in trace] == ["search_restaurants", "add_to_cart", "view_cart", "preview_order"]
        preview = result["preview"]
        assert preview["total"] <= cap and preview["status"] == "Awaiting confirmation"
        item = preview["items"][0]
        assert [item["dish_id"]] == selected and item["quantity"] == 1
        assert not set(item["allergens"]).intersection(excluded)
        if case == "premature":
            assert preview["estimated_eta_minutes"] <= 30 and item["spice_level"] >= 3
        if diet == "jain":
            assert item["jain_friendly"]
        if case == "portions":
            edited = await run_genie_turn(mongo[db], profile, "Please make it two", bearer_token=token,
                                          conversation_id=result["conversation_id"])
            assert edited["cart"]["items"][0]["quantity"] == 2
            assert not edited["preview"] and not edited["order"]


def test_unverified_conversational_advice():
    state = {"intent": "search", "user": {"diet": "veg", "allergens": ["tree_nut"]}}
    for reply in ("Maybe tree nuts are okay?", "Consider chicken instead", "Would you eat non-veg?"):
        assert grounded_reply(state, reply) != reply
    assert grounded_reply(state, "Which city are you in?") == "Which city are you in?"


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Temporary replica set only")
@pytest.mark.asyncio
async def test_no_match_sse_and_saved_history(monkeypatch):
    from pymongo import AsyncMongoClient
    from backend.agents.genie_agent import stream_genie_turn

    async def stream():
        fn = NS(name="search_restaurants", arguments=json.dumps(dict(purpose="browse", dish_category="dessert")))
        yield NS(choices=[NS(delta=NS(content="Would you be open to allowing tree‑nut ingredients?",
                                      tool_calls=[NS(id="search", index=0, function=fn)]))])
        yield NS(choices=[], x_groq={"usage": {"prompt_tokens": 12, "completion_tokens": 23}})

    create = client_fixture(monkeypatch, [stream()])
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        assert db.name.startswith("twiggy_test_")
        login = await client.post("/api/eval/token", json=dict(city="Mumbai", diet="veg", allergens=["tree_nut"], budget=900))
        token = login.json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        profile = (await client.get("/api/profile")).json()
        events = [event async for event in stream_genie_turn(
            db, profile, "Find a dessert below 150", bearer_token=token)]
        assert create.await_count == 1
        assert all("allowing" not in event for event in events)
        assert events[-1].startswith("event: done")
        final = json.loads(events[-1].split("data: ", 1)[1])
        assert "unavailable" in final["reply"] and final["usage"]["total_tokens"] == 35
        tokens = [json.loads(e.split("data: ", 1)[1])["text"] for e in events if e.startswith("event: token")]
        assert tokens == [final["reply"]]
        saved = await db.conversations.find_one({"id": final["conversation_id"]})
        assert saved["messages"][-1]["content"] == final["reply"]

@pytest.mark.integration
@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Temporary replica set only")
@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["conflict", "menu", "repeat", "premature_meal"])
async def test_grounded_food_turn(monkeypatch, scenario):
    from pymongo import AsyncMongoClient
    city, diet, allergy, message = {
        "conflict": ("Chennai", "nonveg", "egg", "Bring me two egg biryanis"),
        "menu": ("Mumbai", "veg", "dairy", "Choose a milk-free vegetarian dinner for two"),
        "repeat": ("Delhi", "jain", "gluten", "Pick a wheat-free Jain lunch"),
        "premature_meal": ("Pune", "jain", "gluten", "Choose a Jain supper without wheat"),
    }[scenario]
    selected = {}

    async def provider(**request):
        messages = request["messages"]
        if scenario == "conflict":
            return completion("Could you clarify?")
        if messages[-1]["role"] == "user" or scenario == "repeat":
            return completion(tool="search_restaurants", purpose="meal")
        if scenario == "premature_meal":
            return completion("Which dish?")
        choice = json.loads(messages[-1]["content"])["choices"][0]
        if not selected:
            selected.update(choice)
            return completion(tool="get_menu", restaurant_id=choice["restaurant_name"])
        return completion(tool="add_to_cart", dish_id=choice["id"], quantity=2)

    create = client_fixture(monkeypatch, provider)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        assert db.name.startswith("twiggy_test_")
        auth = await client.post("/api/eval/token", json=dict(city=city, diet=diet, allergens=[allergy], budget=1500))
        token = auth.json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        profile = (await client.get("/api/profile")).json()
        result = await run_genie_turn(db, profile, message, bearer_token=token)
        trace = result["tool_trace"]
        names = [t["tool_name"] for t in trace]
        assert names.count("search_restaurants") == 1 and all(t["status"] == "ok" for t in trace)
        assert not result["order"] and not result["error"]
        if scenario == "conflict":
            assert "egg" in result["reply"] and "allergy" in result["reply"]
            assert trace[0]["arguments_preview"]["portions"] == 2
            assert not result["cart"]["items"] and not result["preview"]
            return
        if scenario == "menu":
            assert trace[1]["arguments_preview"]["restaurant_id"] == selected["restaurant_id"]
        assert create.await_count <= 3
        assert names[-3:] == ["add_to_cart", "view_cart", "preview_order"]
        item = result["preview"]["items"][0]
        assert item["quantity"] == (2 if scenario == "menu" else 1)
        assert allergy not in item["allergens"] and item["dish_name"] in result["reply"]
