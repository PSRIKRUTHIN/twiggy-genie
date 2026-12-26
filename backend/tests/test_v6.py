"""V6 local-only acceptance checks."""
import json
import os

import httpx
import pytest

from backend.routes import evals
from backend.services.commerce import split_group_bill
from backend.tests.test_ordering_eval import token
from evals.audit import dishes, restaurants


@pytest.mark.parametrize("fee,tax", [(37.43, 8.11), (0, 0), (0.01, 0.02)])
def test_split(fee, tax):
    members = [dict(subtotal=n) for n in [51, 51, 51, 0]]
    split_group_bill(members, fee, tax)
    assert round(sum(p["payable"] for p in members), 2) == round(153 + fee + tax, 2)
    assert members[-1]["payable"] == 0
    assert members[0]["payable"] >= members[2]["payable"]


@pytest.mark.asyncio
async def test_public_summary(monkeypatch, tmp_path):
    data = await evals.get_eval_results()
    assert data["metrics"]["passed"] == sum(r["passed"] for r in data["intents"])
    assert all("profile" not in r and "reply" not in r for r in data["intents"])
    path = tmp_path / "fake.json"
    monkeypatch.setattr(evals, "RESULTS_PATH", path)
    data["intents"][0]["address"] = "private"
    path.write_text(json.dumps(data))
    assert (await evals.get_eval_results())["metrics"] is None


@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Isolated server only")
@pytest.mark.integration
@pytest.mark.asyncio
async def test_group_and_session():
    venue = next(r for r in restaurants.values() if r["is_open"]
                 and any(d["veg_type"] == "veg" and d["price"] > 100 and d["restaurant_id"] == r["id"] for d in dishes)
                 and any(d["veg_type"] == "nonveg" and d["restaurant_id"] == r["id"] for d in dishes))
    async with httpx.AsyncClient(base_url=os.environ["TEST_BACKEND_URL"], timeout=40) as c:
        owner, guest = [{"Authorization": "Bearer " + await token(venue["city"], diet)} for diet in ("nonveg", "veg")]
        assert any(r["id"] == venue["id"] for r in (await c.get("/api/groups/restaurants", headers=owner)).json())
        group = (await c.post("/api/groups", headers=owner, json=dict(title="Shared lunch", restaurant_id=venue["id"]))).raise_for_status().json()
        path = "/api/groups/" + group["id"]
        for _ in range(2):
            joined = (await c.post("/api/groups/join", headers=guest, json=dict(share_code=group["share_code"]))).raise_for_status().json()
            assert len(joined["participants"]) == 2
        menu = (await c.get("/api/restaurants/" + venue["id"] + "/menu?include_incompatible=true", headers=guest)).json()["dishes"]
        meat = next(d for d in menu if d["veg_type"] == "nonveg")
        veg = next(d for d in menu if d["veg_type"] == "veg" and d["price"] > 100)
        assert not meat["safety_compatible"] and veg["safety_compatible"]
        add = path + "/items"
        assert (await c.post(add, headers=guest, json=dict(dish_id=meat["id"], quantity=1))).is_client_error
        assert (await c.post(add, headers=owner, json=dict(dish_id=meat["id"], quantity=1))).is_success
        assert (await c.patch(add + "/" + meat["id"], headers=guest, json=dict(quantity=0))).is_client_error
        assert (await c.post(add, headers=guest, json=dict(dish_id=veg["id"], quantity=1))).is_success
        stale = (await c.post(path+"/preview", headers=owner)).raise_for_status().json()
        edit = add + "/" + veg["id"]
        for qty in (0,):
            assert (await c.patch(edit, headers=guest, json=dict(quantity=qty))).is_success
        assert (await c.post(path+"/finalize", headers=owner, json=dict(confirmation_id=stale["confirmation_id"]))).is_client_error
        assert (await c.post(add, headers=guest, json=dict(dish_id=veg["id"], quantity=1))).is_success
        updated = (await c.patch(edit, headers=guest, json=dict(quantity=20))).raise_for_status().json()
        assert (await c.get(path, headers=owner)).json() == updated
        preview = (await c.post(path+"/preview", headers=owner)).raise_for_status().json()
        assert round(sum(p["payable"] for p in updated["participants"]), 2) == preview["total"]
        assert preview["requires_high_value_confirm"] and preview["items"][1]["prep_minutes"] == veg["prep_minutes"]
        confirm = dict(confirmation_id=preview["confirmation_id"])
        assert (await c.post(path+"/finalize", headers=owner, json=confirm)).is_client_error
        grant = (await c.post(path+"/confirm-high-value", headers=owner,
                              json=dict(acknowledge_amount_inr=preview["total"]))).raise_for_status().json()
        confirm["high_value_confirmation_token"] = grant["high_value_confirmation_token"]
        assert (await c.post(path+"/finalize", headers=owner, json=confirm)).is_success
        assert (await c.patch(edit, headers=guest, json=dict(quantity=1))).is_client_error
        assert (await c.post("/api/auth/logout", headers=guest)).is_success
        assert (await c.get("/api/profile", headers=guest)).status_code == 401
        assert (await c.post("/mcp", headers=guest)).status_code == 401
        assert (await c.get("/api/profile", headers=owner)).is_success


@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Isolated server only")
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("existing_cart", [False, True])
@pytest.mark.parametrize("existing_chat", [False, True])
async def test_general_dinner_advice(monkeypatch, existing_cart, existing_chat):
    from pymongo import AsyncMongoClient
    from backend.agents.genie_agent import run_genie_turn
    from backend.tests.test_completion import completion, client_fixture

    prompt = "Recommend three suitable dinner options in Hyderabad under ₹400."
    jwt = await token("Hyderabad", "veg", ["peanut"], 900)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], headers={"Authorization": "Bearer "+jwt}, timeout=45) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        assert db.name.startswith("twiggy_test_")
        user = (await client.get("/api/profile")).raise_for_status().json()
        conv = None
        if existing_chat:
            prior = (await client.post("/api/chat", json={"message": "Suggest mild food under 300"})).raise_for_status().json()
            conv = prior["conversation_id"]
        if existing_cart:
            options = (await client.get("/api/restaurants?open_only=true")).raise_for_status().json()["restaurants"]
            dish = options[0]["matching_dishes"][0]
            (await client.post("/api/cart/items", json={"dish_id": dish["id"], "quantity": 1})).raise_for_status()
        before = await db.carts.find_one({"user_id": user["id"]})
        answers = [completion(tool="recommend_dishes", count=3),
                   completion(tool="search_restaurants", purpose="recommend", dish_category="dinner"),
                   completion(tool="search_restaurants", purpose=None, dish_name=None),
                   completion(tool="search_restaurants", purpose="meal", dish_name="dinner", portions=3,
                              restaurant_name="earlier venue", city="Delhi", max_total=300, min_rating=5)]
        create = client_fixture(monkeypatch, [answers[2*existing_chat+existing_cart]])
        result = await run_genie_turn(db, user, prompt, conversation_id=conv, bearer_token=jwt)
        assert create.await_count == 1 and not result["error"], result["reply"]
        assert not existing_chat or result["conversation_id"] == conv
        trace, = result["tool_trace"]
        assert (trace["tool_name"], trace["status"], trace["transport"]) == ("search_restaurants","ok","streamable_http")
        args = trace["arguments_preview"]
        assert args["city"] == "Hyderabad" and args["max_total"] == 400 and args["portions"] == 1
        assert args["veg_only"] and args["exclude_allergens"] == ["peanut"]
        assert not {"restaurant_name","dish_name","dish_category","min_rating","max_spice"} & args.keys()
        assert len(result["restaurants"]) == 3, result["reply"]
        for r in result["restaurants"]:
            d, = r["matching_dishes"]
            assert d["veg_type"] == "veg" and "peanut" not in d["allergens"] and d["estimated_total"] <= 400
            assert d["name"] in result["reply"] and r["name"] in result["reply"]
        assert "couldn't verify" not in result["reply"] and not result["order"] and not result["preview"]
        assert before == await db.carts.find_one({"user_id": user["id"]})
        assert not await db.confirmations.find_one({"user_id": user["id"]})


@pytest.mark.parametrize("message", [
    "Bhai teen sau pachaas rupaye ke andar dinner suggest karo",
    "Saadhe teen sau tak khana dikhao",
    "Teen options dikhao, 350 rupay se kam mein",
    "Mera budget hai three hundred fifty rupees",
    "तीन सौ पचास रुपये के अंदर खाना दिखाओ",
    "Show 3 dinner options under ₹350 in 30 minutes",
])
def test_voice_budget(message):
    from backend.agents.nodes import extract_budget_from_message
    assert extract_budget_from_message(message) == 350


@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Isolated server only")
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("message,condition", [
    ("Hyderabad mein teen sau pachaas rupaye ke andar dinner suggest karo", None),
    ("Suggest something based on today's weather under ₹350", "rainy"),
    ("Recommend food for this weather under ₹350", "unavailable"),
    ("What should I eat right now under ₹350?", None),
])
async def test_context_search(monkeypatch, message, condition):
    from pymongo import AsyncMongoClient
    from unittest.mock import AsyncMock
    from backend.agents import nodes
    from backend.agents.genie_agent import run_genie_turn
    from backend.tests.test_completion import completion, client_fixture

    weather = AsyncMock(return_value={"condition": condition, "available": condition == "rainy"})
    monkeypatch.setattr(nodes, "fetch_weather_context", weather)
    monkeypatch.setattr(nodes, "get_meal_slot", lambda: "Dinner")
    jwt = await token("Hyderabad", "veg", ["peanut"], 900)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], headers={"Authorization": "Bearer "+jwt}) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        user = (await client.get("/api/profile")).raise_for_status().json()
        assert user["default_budget"] == 900
        create = client_fixture(monkeypatch, [completion("Please specify a restaurant.")])
        result = await run_genie_turn(db, user, message, bearer_token=jwt)
        assert create.await_count == 1 and weather.await_count == int(bool(condition))
        assert "Dinner" in create.await_args.kwargs["messages"][0]["content"]
        trace, = result["tool_trace"]
        assert trace["arguments_preview"]["max_total"] == 350
        assert trace["tool_name"] == "search_restaurants" and trace["status"] == "ok"
        assert len(result["restaurants"]) == 3 and all(
            r["matching_dishes"][0]["estimated_total"] <= 350 for r in result["restaurants"])
        if condition:
            assert ("rainy" if condition == "rainy" else "couldn't verify the weather") in result["reply"]
        assert not result["cart"]["items"] and (await client.get("/api/cart")).json()["budget_limit"] == 900


def test_production_cookie(monkeypatch):
    from fastapi import Response
    from types import SimpleNamespace
    from backend.services import browser_session
    monkeypatch.setattr(browser_session, "get_settings", lambda: SimpleNamespace(
        _is_production=True, access_token_expire_minutes=15))
    for value, age in (("dummy","900"), ("","0")):
        res = Response()
        browser_session.set_session(res, value)
        cookie = res.headers["set-cookie"].lower()
        assert all(k in cookie for k in ("__host-twiggy=", "secure", "httponly", "samesite=none",
                                          "partitioned", "path=/", "max-age="+age))
        assert "domain=" not in cookie


@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Isolated server only")
@pytest.mark.integration
@pytest.mark.asyncio
async def test_browser_login_session_logout():
    import secrets
    from backend.services.security import create_access_token
    base = os.environ["TEST_BACKEND_URL"]
    headers = {"origin":base, "X-Twiggy-Session":"browser"}
    login = dict(email=secrets.token_hex(8)+"@example.com", password=secrets.token_hex(16))
    async with httpx.AsyncClient(base_url=base, timeout=25) as c:
        created = await c.post("/api/auth/browser/register", json=dict(**login, name="Test User"), headers=headers)
        assert created.status_code == 201 and "access_token" not in created.json()
        assert "httponly" in created.headers["set-cookie"].lower()
        uid = created.json()["id"]
        assert (await c.get("/api/profile", headers=headers)).json()["id"] == uid
        assert (await c.post("/mcp", headers=headers)).status_code == 401
        assert (await c.get("/api/cart", headers={**headers,"X-Twiggy-User":"different"})).status_code == 401
        for invalid in ({"origin":base}, {**headers,"origin":"https://foreign.invalid"}):
            assert (await c.post("/api/auth/logout", headers=invalid)).status_code == 403
        old = c.cookies.get("twiggy_local")
        assert (await c.post("/api/auth/logout", headers=headers)).is_success
        assert not c.cookies.get("twiggy_local")
        for value in (old,create_access_token(uid,login["email"],expires_minutes=-1)):
            assert (await c.get("/api/auth/session",headers={**headers,"cookie":"twiggy_local="+value})).status_code == 401
        assert (await c.post("/api/auth/browser/login", headers=headers, json=login)).is_success
        restored = await c.get("/api/auth/session", headers=headers)
        assert restored.json()["id"] == uid and restored.headers["cache-control"] == "no-store"
        assert (await c.get("/api/cart",headers=headers)).json()["user_id"] == uid
        bearer = (await c.post("/api/auth/login", json=login)).json()["access_token"]
        assert (await c.get("/api/profile", headers={"Authorization":"Bearer "+bearer})).json()["id"] == uid
