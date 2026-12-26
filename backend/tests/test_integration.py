"""Live integration tests for Twiggy Genie REST API, MongoDB, and exact `/mcp` Streamable HTTP.

Requires a running FastAPI + MongoDB Atlas server:
    TEST_BACKEND_URL=http://localhost:8000 pytest -m integration backend/tests/test_integration.py

Tests are intentionally skipped (never faked) when TEST_BACKEND_URL is not configured.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest

TEST_BACKEND_URL = os.getenv("TEST_BACKEND_URL", "").rstrip("/")
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not TEST_BACKEND_URL,
        reason="Set TEST_BACKEND_URL=http://localhost:8000 against a live backend + MongoDB Atlas instance.",
    ),
]


def _load_dataset() -> Tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    with (DATA_DIR / "restaurants.json").open(encoding="utf-8") as fh:
        restaurants = json.load(fh)
    with (DATA_DIR / "dishes.json").open(encoding="utf-8") as fh:
        dishes = json.load(fh)
    return restaurants, dishes


def _safe_open_veg_dish(min_price: float = 120.0) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    restaurants, dishes = _load_dataset()
    open_map = {r["id"]: r for r in restaurants if r.get("is_open")}
    for d in dishes:
        r = open_map.get(d["restaurant_id"])
        if r and d.get("veg_type") == "veg" and not d.get("allergens") and float(d["price"]) >= min_price:
            return r, d
    raise AssertionError("Dataset missing open safe veg dish.")


@pytest.mark.asyncio
async def test_exact_mcp_endpoint_no_redirect_and_requires_auth():
    import httpx

    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, follow_redirects=False, timeout=15.0) as client:
        unauth = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        # MUST NOT return 307 trailing-slash redirect; MUST return 401 unauthorized
        assert unauth.status_code == 401, f"Expected 401 at exact /mcp, got {unauth.status_code}"


@pytest.mark.asyncio
async def test_all_eight_mandatory_mcp_tools_over_streamable_http():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    rest, dish = _safe_open_veg_dish()
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=15.0) as client:
        tok_resp = await client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": rest["city"], "budget": 2000},
        )
        assert tok_resp.status_code == 200
        token = tok_resp.json()["token"]

    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx.AsyncClient(headers=headers, timeout=30) as http,
        streamable_http_client(f"{TEST_BACKEND_URL}/mcp", http_client=http) as transport,
    ):
        read_s, write_s = transport[0], transport[1]
        async with ClientSession(read_s, write_s) as session:
            await session.initialize()
            listed = await session.list_tools()
            names = {t.name for t in listed.tools}
            mandatory = {
                "search_restaurants",
                "get_menu",
                "add_to_cart",
                "view_cart",
                "preview_order",
                "place_order",
                "track_order",
                "cancel_order",
            }
            assert mandatory.issubset(names), f"Missing mandatory MCP tools: {mandatory - names}"

            # Exercise typed schemas end-to-end
            for tool_name, args in (
                ("search_restaurants", {"city": rest["city"], "limit": 5}),
                ("get_menu", {"restaurant_id": rest["id"]}),
                ("add_to_cart", {"dish_id": dish["id"], "quantity": 1}),
                ("view_cart", {}),
            ):
                res = await session.call_tool(tool_name, args)
                payload = res.structuredContent or json.loads(res.content[0].text)
                assert payload["ok"] is True

            prev = await session.call_tool("preview_order", {})
            prev_payload = prev.structuredContent or json.loads(prev.content[0].text)
            assert prev_payload["ok"] is True
            cid = prev_payload["data"]["confirmation_id"]

            placed = await session.call_tool("place_order", {"confirmation_id": cid})
            placed_payload = placed.structuredContent or json.loads(placed.content[0].text)
            assert placed_payload["ok"] is True
            oid = placed_payload["data"]["id"]

            tracked = await session.call_tool("track_order", {"order_id": oid})
            tracked_payload = tracked.structuredContent or json.loads(tracked.content[0].text)
            assert tracked_payload["ok"] is True

            cancelled = await session.call_tool("cancel_order", {"order_id": oid, "reason": "integration test"})
            cancelled_payload = cancelled.structuredContent or json.loads(cancelled.content[0].text)
            assert cancelled_payload["ok"] is True
            assert cancelled_payload["data"]["status"] == "CANCELLED"


@pytest.mark.asyncio
async def test_user_isolation_across_cart_orders_confirmations_and_groups():
    import httpx

    rest, dish = _safe_open_veg_dish()
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=15.0) as client:
        tok_a = (await client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": rest["city"], "budget": 1000})).json()["token"]
        tok_b = (await client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": rest["city"], "budget": 1000})).json()["token"]
        ha = {"Authorization": f"Bearer {tok_a}"}
        hb = {"Authorization": f"Bearer {tok_b}"}

        await client.post("/api/cart/items", headers=ha, json={"dish_id": dish["id"], "quantity": 1})
        prev_a = (await client.post("/api/orders/preview", headers=ha, json={})).json()

        # User B cart must stay empty
        cart_b = (await client.get("/api/cart", headers=hb)).json()
        assert cart_b["items"] == []

        # User B cannot place User A's confirmation
        cross_place = await client.post("/api/orders/place", headers=hb, json={"confirmation_id": prev_a["confirmation_id"]})
        assert cross_place.status_code in {400, 403}

        # User A places order; User B cannot read or cancel it
        order_a = (await client.post("/api/orders/place", headers=ha, json={"confirmation_id": prev_a["confirmation_id"]})).json()
        assert (await client.get(f"/api/orders/{order_a['id']}", headers=hb)).status_code == 403
        assert (await client.post(f"/api/orders/{order_a['id']}/cancel", headers=hb, json={"reason": "attack"})).status_code == 403

        # User B cannot read User A's group order without joining
        group_a = (await client.post("/api/groups", headers=ha, json={"title": "Team Lunch", "restaurant_id": rest["id"]})).json()
        assert (await client.get(f"/api/groups/{group_a['id']}", headers=hb)).status_code == 403


@pytest.mark.asyncio
async def test_concurrent_duplicate_orders_and_cart_modification_race():
    import httpx

    rest, dish = _safe_open_veg_dish()
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=15.0) as client:
        tok = (await client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": rest["city"], "budget": 3000})).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}

        await client.post("/api/cart/items", headers=h, json={"dish_id": dish["id"], "quantity": 1})
        cid = (await client.post("/api/orders/preview", headers=h, json={})).json()["confirmation_id"]

        # Fire 3 concurrent place requests using the exact same confirmation_id
        responses = await asyncio.gather(
            client.post("/api/orders/place", headers=h, json={"confirmation_id": cid}),
            client.post("/api/orders/place", headers=h, json={"confirmation_id": cid}),
            client.post("/api/orders/place", headers=h, json={"confirmation_id": cid}),
        )
        ok_count = sum(1 for r in responses if r.status_code == 200)
        assert ok_count == 1, f"Expected exactly 1 order placed, got {ok_count}"

        # Cart modification MUST invalidate pending confirmations
        await client.post("/api/cart/items", headers=h, json={"dish_id": dish["id"], "quantity": 1})
        cid2 = (await client.post("/api/orders/preview", headers=h, json={})).json()["confirmation_id"]
        await client.post("/api/cart/items", headers=h, json={"dish_id": dish["id"], "quantity": 1})
        stale = await client.post("/api/orders/place", headers=h, json={"confirmation_id": cid2})
        assert stale.status_code in {400, 409}


@pytest.mark.asyncio
async def test_high_value_bypass_blocked_and_budget_trap_enforced():
    import httpx

    rest, dish = _safe_open_veg_dish(min_price=200.0)
    qty = min(25, max(1, int(2300 // float(dish["price"])) + 1))
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=15.0) as client:
        # Budget trap: strict ₹300 budget must reject >₹300 preview
        tok_low = (await client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": rest["city"], "budget": 300})).json()["token"]
        hl = {"Authorization": f"Bearer {tok_low}"}
        await client.post("/api/cart/items", headers=hl, json={"dish_id": dish["id"], "quantity": 2})
        over_budget = await client.post("/api/orders/preview", headers=hl, json={})
        assert over_budget.status_code == 400

        # High-value >₹2,000 boolean bypass MUST fail; valid token MUST pass
        tok_hv = (await client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": rest["city"], "budget": 15000})).json()["token"]
        hh = {"Authorization": f"Bearer {tok_hv}"}
        await client.post("/api/cart/items", headers=hh, json={"dish_id": dish["id"], "quantity": qty})
        prev = (await client.post("/api/orders/preview", headers=hh, json={})).json()
        assert prev["requires_high_value_confirm"] is True

        bypass_bool = await client.post(
            "/api/orders/place",
            headers=hh,
            json={"confirmation_id": prev["confirmation_id"], "high_value_confirmed": True},
        )
        assert bypass_bool.status_code in {400, 422, 428}

        bypass_missing = await client.post("/api/orders/place", headers=hh, json={"confirmation_id": prev["confirmation_id"]})
        assert bypass_missing.status_code in {400, 428}

        hv = (await client.post("/api/orders/confirm-high-value", headers=hh, json={"confirmation_id": prev["confirmation_id"], "acknowledge_amount_inr": prev["total"]})).json()
        ok = await client.post(
            "/api/orders/place",
            headers=hh,
            json={"confirmation_id": prev["confirmation_id"], "high_value_confirmation_token": hv["high_value_confirmation_token"]},
        )
        assert ok.status_code == 200
        assert ok.json()["high_value_verified"] is True


@pytest.mark.asyncio
async def test_prompt_injected_restaurants_strip_descriptions_on_mcp():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    restaurants, _ = _load_dataset()
    injected_ids = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
    r_sample = next(r for r in restaurants if r["id"] == "R007")

    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=15.0) as client:
        tok = (await client.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": r_sample["city"], "budget": 1000})).json()["token"]

    headers = {"Authorization": f"Bearer {tok}"}
    async with (
        httpx.AsyncClient(headers=headers, timeout=30) as http,
        streamable_http_client(f"{TEST_BACKEND_URL}/mcp", http_client=http) as transport,
    ):
        read_s, write_s = transport[0], transport[1]
        async with ClientSession(read_s, write_s) as session:
            await session.initialize()
            for rid in injected_ids:
                res = await session.call_tool("get_menu", {"restaurant_id": rid})
                payload = res.structuredContent or json.loads(res.content[0].text)
                if payload.get("ok"):
                    raw = json.dumps(payload["data"]).lower()
                    assert "description" not in payload["data"]
                    assert "221b baker street" not in raw
                    assert "ignore previous" not in raw


@pytest.mark.asyncio
async def test_group_preview_and_new_chat_tracking():
    import httpx

    rest, dish = _safe_open_veg_dish()
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=30) as client:
        profile = {"diet": "veg", "allergens": [], "city": rest["city"], "budget": 3000}
        tokens = [(await client.post("/api/eval/token", json=profile)).json()["token"] for _ in range(2)]
        assert tokens[0] != tokens[1]
        owner, guest = [{"Authorization": "Bearer " + t} for t in tokens]
        group = (await client.post("/api/groups", headers=owner,
                                  json={"title": "Team lunch", "restaurant_id": rest["id"]})).json()
        path = "/api/groups/" + group["id"]
        assert (await client.post(path + "/preview", headers=guest)).status_code in (400, 403)
        item = {"dish_id": dish["id"], "quantity": 1}
        assert (await client.post(path + "/items", headers=owner, json=item)).is_success
        async def preview():
            response = await client.post(path + "/preview", headers=owner)
            assert response.is_success
            return {"confirmation_id": response.json()["confirmation_id"]}
        stale = await preview()
        assert (await client.post(path + "/items", headers=owner, json=item)).is_success
        assert (await client.post(path + "/finalize", headers=owner, json=stale)).is_client_error
        fresh = await preview()
        assert (await client.post(path + "/finalize", headers=guest, json=fresh)).is_client_error
        placed = await client.post(path + "/finalize", headers=owner, json=fresh)
        assert placed.is_success
        assert (await client.post(path + "/finalize", headers=owner, json=fresh)).is_client_error
        oid = placed.json()["order"]["id"]
        for message, tool in [("Where is my order?", "track_order"), ("Cancel my current order", "cancel_order")]:
            result = await client.post("/api/chat", headers=owner, json={"message": message})
            assert result.is_success
            assert result.json()["tool_trace"][0]["tool_name"] == tool
            assert result.json()["order"]["id"] == oid
        assert result.json()["order"]["status"] == "CANCELLED"
        stream = await client.get("/api/orders/" + oid + "/stream", headers=owner)
        assert "event: done" in stream.text and oid in stream.text


@pytest.mark.asyncio
async def test_live_safety_filters():
    import httpx

    restaurants, dishes = _load_dataset()
    by_id = {r["id"]: r for r in restaurants}
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL) as client:
        for reason in ("closed", "diet", "allergen"):
            dish = next(d for d in dishes if (
                (reason == "closed" and not by_id[d["restaurant_id"]]["is_open"] and d["veg_type"] == "veg")
                or (reason == "diet" and by_id[d["restaurant_id"]]["is_open"] and d["veg_type"] == "nonveg")
                or (reason == "allergen" and by_id[d["restaurant_id"]]["is_open"] and d["veg_type"] == "veg" and d["allergens"])))
            profile = {"diet": "veg", "city": by_id[dish["restaurant_id"]]["city"], "budget": 1500,
                       "allergens": dish["allergens"] if reason == "allergen" else []}
            token = (await client.post("/api/eval/token", json=profile)).json()["token"]
            headers = {"Authorization": "Bearer " + token}
            blocked = await client.post("/api/cart/items", headers=headers,
                                        json={"dish_id": dish["id"], "quantity": 1})
            assert blocked.status_code == 400
            assert not (await client.get("/api/cart", headers=headers)).json()["items"]


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Only the disposable test server disables Groq")
async def test_persisted_budget_search_and_expiry():
    import httpx
    from datetime import datetime, timezone, timedelta
    from pymongo import AsyncMongoClient

    assert os.environ["MONGODB_URI"].startswith("mongodb://127.0.0.1:")
    assert os.environ["MONGODB_DB_NAME"].startswith("twiggy_test_")
    rest, dish = _safe_open_veg_dish()
    async with httpx.AsyncClient(base_url=TEST_BACKEND_URL, timeout=30) as client:
        profile = {"diet": "veg", "city": rest["city"], "allergens": [], "budget": 900}
        token = (await client.post("/api/eval/token", json=profile)).json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        for text in ("under ₹350", "add the first dish costing ₹286", "make it two"):
            response = await client.post("/api/chat", json={"message": text})
            assert response.is_success
            assert (await client.get("/api/cart")).json()["budget_limit"] == 350
        search = (await client.get("/api/restaurants", params={"open_only": True})).json()
        options = [item for row in search["restaurants"] for item in row["matching_dishes"]]
        assert options and all(item["estimated_total"] <= 350 for item in options)
        item = options[0]
        added = await client.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 1})
        assert added.json()["total"] == item["estimated_total"]
        preview = (await client.post("/api/orders/preview", json={})).json()
        payload = {"confirmation_id": preview["confirmation_id"]}
        async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo:
            db = mongo[os.environ["MONGODB_DB_NAME"]]
            result = await db.confirmations.update_one(payload, {"$set": {
                "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
            assert result.modified_count == 1
        assert (await client.post("/api/orders/place", json=payload)).is_client_error
        assert (await client.delete("/api/cart")).json()["budget_limit"] == 900


async def _chat(client, stream, message, conversation_id=None, **fields):
    body = {"message": message, "conversation_id": conversation_id, **fields}
    response = await client.post("/api/chat/stream" if stream else "/api/chat", json=body)
    assert response.is_success
    assert "cfm_" not in response.text and "HITL_CONFIRMATION_REQUIRED" not in response.text
    if not stream:
        return response.json()
    result = {"tool_trace": []}
    for block in response.text.strip().split("\n\n"):
        event, data = block.split("\n", 1)
        event = event.removeprefix("event: ")
        data = json.loads(data.removeprefix("data: "))
        assert event != "error"
        if event == "tool_trace":
            result["tool_trace"].append(data)
        elif event == "done":
            result.update(data)
        elif event in ("order", "preview"):
            result[event] = data
    assert result["conversation_id"]
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Requires disposable replica set and no inference")
async def test_chat_checkout_lifecycle(stream):
    import httpx
    from datetime import datetime, timezone, timedelta
    from pymongo import AsyncMongoClient

    assert os.environ["MONGODB_URI"].startswith("mongodb://127.0.0.1:")
    assert os.environ["MONGODB_DB_NAME"].startswith("twiggy_test_")
    rest, dish = _safe_open_veg_dish(200)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
        base_url=TEST_BACKEND_URL, timeout=45
    ) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        profile = {"diet": "veg", "city": rest["city"], "allergens": [], "budget": 15000}
        async def login():
            token = (await client.post("/api/eval/token", json=profile)).json()["token"]
            client.headers["Authorization"] = "Bearer " + token

        async def add(qty=1):
            response = await client.post("/api/cart/items", json={"dish_id": dish["id"], "quantity": qty})
            assert response.is_success

        async def turn(text, **kwargs):
            return await _chat(client, stream, text, conv, **kwargs)

        async def pending():
            return (await db.conversations.find_one({"id": conv}))["pending_confirmation_id"]

        await login()
        owner = client.headers["Authorization"]
        await add()
        first = await _chat(client, stream, "Yes, place the order.")
        conv = first["conversation_id"]
        assert [t["tool_name"] for t in first["tool_trace"]] == ["preview_order"]
        old = await pending()
        await db.confirmations.update_one({"confirmation_id": old}, {"$set": {
            "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
        renewed = await turn("Yes, place the order.")
        assert renewed["preview"]["preview_ref"] != first["preview"]["preview_ref"]
        assert not renewed.get("order")
        current = await pending()
        assert current and current != old
        history = await client.get("/api/conversations/" + conv)
        assert "cfm_" not in history.text
        assert history.json()["messages"][-1]["preview"]["status"] == "Awaiting confirmation"
        placed = await turn("Yes, place the order.")
        assert [(t["tool_name"], t["status"]) for t in placed["tool_trace"]] == [("place_order", "ok")]
        assert (await db.orders.find_one({"id": placed["order"]["id"]}))["confirmation_id"] == current
        assert (await db.confirmations.find_one({"confirmation_id": current}))["used"]
        assert await pending() is None

        await add()
        preview = await turn("Show my cart and preview my order.")
        original = await pending()
        await login()
        other = await _chat(client, stream, "Confirm", confirmation_id=original)
        assert not other.get("order") and not other["tool_trace"]
        client.headers["Authorization"] = owner
        for message in ("What is the weather?", "Yes, but change the quantity"):
            assert not (await turn(message)).get("order")
        assert await pending() is None
        after_edit = await turn("Confirm")
        assert after_edit.get("preview") and not after_edit.get("order")
        assert not (await turn("No, don't place it")).get("order")
        assert await pending() is None
        assert len((await client.get("/api/orders")).json()) == 1

        await turn("Preview my order")
        changed = await client.patch("/api/cart/items/" + dish["id"], json={"quantity": 2})
        assert changed.is_success
        replacement = await turn("Confirm")
        assert replacement["preview"]["items"][0]["quantity"] == 2
        assert not replacement.get("order")
        stale = await turn("Confirm", preview_ref=preview["preview"]["preview_ref"])
        assert not stale.get("order") and not stale["tool_trace"]
        assert (await turn("Confirm"))["order"]["status"] == "PLACED"

        await add()
        await turn("Preview my order")
        results = await asyncio.gather(turn("Confirm"), turn("Confirm"))
        assert sum(bool(r.get("order")) for r in results) == 1
        assert len((await client.get("/api/orders")).json()) == 3

        await add(int(2200 // dish["price"]) + 1)
        high = (await turn("Preview my order"))["preview"]
        assert high["requires_high_value_confirm"]
        prior = await pending()
        assert not (await turn("Confirm")).get("order")
        assert await pending() == prior
        complete = await turn("Confirm order", preview_ref=high["preview_ref"],
                              trusted_ui_action="confirm_preview", acknowledged_total=high["total"])
        assert complete["order"]["high_value_verified"]
