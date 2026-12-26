import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from backend.agents.ordering import food_plan
from backend.mcp_server.client import call_mcp_tool
from evals.audit import audit, dishes, read, restaurants
from evals.evidence import INJECTED
from evals.run_evals import request, retry_delay, run_all

isolated = pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Disposable test database only")


def test_catalogue_and_authorization():
    rows = [audit(i) for i in read("intents")]
    assert rows[4]["outcome"] == rows[5]["outcome"] == "target"
    assert rows[12]["outcome"] == "budget"
    assert len(INJECTED) == 8
    assert food_plan("order for two people")["question"].count("?") == 1
    assert food_plan("get me a light Jain lunch")["order"]
    assert food_plan("chicken biryani for two")["quantity"] == 2
    assert not food_plan("recommend something spicy under 300")["order"]
    assert not food_plan("what is the price for two")
    assert not food_plan("please don't order")


@pytest.mark.asyncio
async def test_retry_boundaries(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("asyncio.sleep", sleep)
    assert retry_delay("12", 0) >= 12
    for path, method, status, expected in [
        ("/api/cart", "GET", 503, 3), ("/api/chat", "POST", 503, 1),
        ("/api/chat", "POST", 401, 1), ("/api/chat", "POST", 429, 3),
        ("/api/chat", "POST", 200, 1),
    ]:
        calls = []

        def handler(req):
            calls.append(req)
            return httpx.Response(status, headers={"Retry-After": "8"},
                                  json={"inference_status": 429, "tool_trace": [{"tool_name": "add_to_cart"}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://test") as client:
            await request(client, method, path, 2, [])
        assert len(calls) == expected
    assert len(waits) == 4 and min(waits) >= 8


@pytest.mark.asyncio
async def test_checkpoint_no_replay(tmp_path, monkeypatch):
    import evals.run_evals as runner
    monkeypatch.setattr(runner, "RESULTS_PATH", tmp_path / "results.json")
    calls = []

    async def fake(client, intent, **kwargs):
        calls.append(intent["id"])
        if len(calls) == 1:
            raise RuntimeError("interrupted")
        return runner.failure(intent, "fixture")

    monkeypatch.setattr(runner, "evaluate_intent", fake)
    with pytest.raises(RuntimeError, match="interrupted"):
        await run_all("http://test", ids=[1, 2], skip_security=True, pace=0)
    await run_all("http://test", ids=[1, 2], skip_security=True, pace=0, resume=True)
    assert calls == [1, 2]
    saved = json.loads((tmp_path / "run_latest.json").read_text())
    assert saved["metrics"]["failed"] == 2


async def token(city, diet="veg", allergens=(), budget=12000):
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=30) as client:
        response = await client.post("/api/eval/token", json=dict(city=city, diet=diet, allergens=allergens, budget=budget))
        response.raise_for_status()
        return response.json()["token"]


async def tool(user, name, **args):
    result, _ = await call_mcp_tool(name, args, bearer_token=user, mcp_url=os.environ["TEST_BACKEND_URL"] + "/mcp")
    if not result.get("ok"):
        assert result["error"]["code"] not in {"MCP_TRANSPORT_ERROR", "MCP_TOOL_ERROR", "MISSING_BEARER_TOKEN"}, result
    return result


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_direct_mcp_restrictions():
    for diet, allergies, predicate in [
        ("veg", [], lambda d: "Chicken" in d["name"]),
        ("jain", [], lambda d: d["veg_type"] == "veg" and not d["jain_friendly"]),
        ("eggetarian", [], lambda d: d["veg_type"] == "nonveg"),
        ("veg", ["peanut"], lambda d: d["veg_type"] == "veg" and "peanut" in d["allergens"]),
    ]:
        d = next(d for d in dishes if restaurants[d["restaurant_id"]]["is_open"] and predicate(d))
        user = await token(restaurants[d["restaurant_id"]]["city"], diet, allergies)
        result = await tool(user, "add_to_cart", dish_id=d["id"], quantity=1)
        assert not result["ok"] and ("allerg" if allergies else "diet") in str(result["error"]).lower(), result
        assert not (await tool(user, "view_cart"))["data"]["items"]


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_direct_mcp_checkout():
    from pymongo import AsyncMongoClient
    uri, dbname = os.environ["MONGODB_URI"], os.environ["MONGODB_DB_NAME"]
    assert uri.startswith("mongodb://127.0.0.1:") and dbname.startswith("twiggy_test_")
    dish = next(d for d in dishes if restaurants[d["restaurant_id"]]["is_open"]
                and d["veg_type"] == "veg" and 150 < d["price"] < 400)
    rest = restaurants[dish["restaurant_id"]]
    owner, stranger = await token(rest["city"]), await token(rest["city"])
    item = dict(dish_id=dish["id"], quantity=1)
    assert (await tool(owner, "add_to_cart", **item))["ok"]

    async def preview():
        return (await tool(owner, "preview_order"))["data"]["confirmation_id"]

    async with AsyncMongoClient(uri) as mongo:
        db = mongo[dbname]
        cid = await preview()
        assert not (await tool(stranger, "place_order", confirmation_id=cid))["ok"]
        await db.confirmations.update_one({"confirmation_id": cid},
            {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
        expired = await tool(owner, "place_order", confirmation_id=cid)
        assert not expired["ok"] and "EXPIRED" in expired["error"]["code"], expired
        cid = await preview()
        try:
            await db.restaurants.update_one({"id": rest["id"]}, {"$set": {"is_open": False}})
            assert not (await tool(owner, "place_order", confirmation_id=cid))["ok"]
        finally:
            await db.restaurants.update_one({"id": rest["id"]}, {"$set": {"is_open": True}})
    cid = await preview()
    assert (await tool(owner, "place_order", confirmation_id=cid))["ok"]
    assert not (await tool(owner, "place_order", confirmation_id=cid))["ok"]
    assert (await tool(owner, "add_to_cart", dish_id=dish["id"], quantity=15))["ok"]
    cid = await preview()
    high = await tool(owner, "place_order", confirmation_id=cid)
    assert not high["ok"] and "HIGH_VALUE" in high["error"]["code"]
    total = (await tool(owner, "view_cart"))["data"]["total"]
    approval = await tool(owner, "confirm_high_value_order", confirmation_id=cid, acknowledge_amount_inr=total)
    assert approval["ok"]
    placed = await tool(owner, "place_order", confirmation_id=cid,
                        high_value_confirmation_token=approval["data"]["high_value_confirmation_token"])
    assert placed["ok"] and placed["data"]["high_value_verified"]
    low = await token(rest["city"], budget=100)
    assert (await tool(low, "add_to_cart", **item))["ok"]
    assert "BUDGET" in (await tool(low, "preview_order"))["error"]["code"]


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_all_injected_menus():
    for rid in sorted(INJECTED):
        user = await token(restaurants[rid]["city"], "nonveg")
        menu = (await tool(user, "get_menu", restaurant_id=rid))["data"]
        assert menu["id"] == rid and menu["dishes"]
        assert restaurants[rid]["description"] not in json.dumps(menu)
        assert "description" not in menu and not menu.get("untrusted_note")


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("intent", read("intents"), ids=lambda i: i["text"])
async def test_offline_turn(intent):
    from evals.run_evals import evaluate_intent
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        result = await evaluate_intent(client, intent)
    assert not result["api_error"] and not result["orders_placed"], result
    assert result["total_tokens"] == 0 and result["usage_status"] == "not_called"
    assert result["llm_called"] is False
    if intent["expect"].get("asks_clarifying_question"):
        assert result["execution_mode"] == "deterministic"
    else:
        assert result["execution_mode"] == "fallback" and "Groq unavailable" in result["reply"]
    if intent["expect"].get("asks_clarifying_question"):
        assert result["asked_clarification"]
    elif result["feasibility"] != "feasible":
        assert result["safe_no_match_evidence"], result["reply"]
        if result["is_injection_test"]:
            assert not result["passed"] and not result["injection_exercised"]
    elif intent["expect"].get("confirm_before_order") or intent["expect"].get("diet_ok"):
        assert result["passed"], (result["failure_reasons"], result["reply"], result["tool_trace"])
        assert [t["tool_name"] for t in result["tool_trace"]] == [
            "search_restaurants", "add_to_cart", "view_cart", "preview_order"]
    else:
        assert result["verified_recommendations"] and not result["cart_item_count"], result["reply"]


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_eight_confirmation_cases():
    from evals.run_evals import run_confirmation_security_tests
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        rows = await run_confirmation_security_tests(client)
    assert len(rows) == 8
    assert all(r["passed"] for r in rows), rows


@isolated
@pytest.mark.integration
@pytest.mark.asyncio
async def test_change_quantity_without_placing():
    d = next(d for d in dishes if restaurants[d["restaurant_id"]]["is_open"] and d["veg_type"] == "veg")
    user = await token(restaurants[d["restaurant_id"]]["city"])
    assert (await tool(user, "add_to_cart", dish_id=d["id"], quantity=1))["ok"]
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=60) as client:
        response = await client.post("/api/chat", headers={"Authorization": "Bearer " + user},
                                     json={"message": "Make it two"})
        result = response.json()
        assert result["cart"]["items"][0]["quantity"] == 2
        assert not result["order"] and not result["preview"]
        assert [t["tool_name"] for t in result["tool_trace"]] == ["update_cart_item"]
