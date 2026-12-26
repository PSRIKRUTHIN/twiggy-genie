"""Open-Meteo contract and weather-aware read-only chat."""
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
from pymongo import AsyncMongoClient

from backend.agents.genie_agent import run_genie_turn
from backend.services import recommendations as service
from backend.tests.test_completion import client_fixture, completion
from backend.tests.test_ordering_eval import token

pytestmark = pytest.mark.asyncio


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(service, "_weather_cache", {})
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    data = {"utc_offset_seconds": 19800, "current_units": {"temperature_2m": "°C"},
            "current": {"temperature_2m": 23, "weather_code": 3, "time": now.isoformat(timespec="minutes")}}
    get = AsyncMock(return_value=httpx.Response(200, json=data, request=httpx.Request("GET", "https://example.org")))
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    return get, data


async def test_city_cache(provider, monkeypatch):
    get, _ = provider
    for city, coords in service.CITY_DEFAULT_COORDS.items():
        result = await service.fetch_weather_context(city)
        assert result["sky"] == "overcast" and result["temperature_c"] == 23
        params = get.await_args.kwargs["params"]
        assert params["timezone"] == "Asia/Kolkata"
        assert (params["latitude"], params["longitude"]) == coords
    monkeypatch.setattr(service, "get_meal_slot", lambda: "Dinner")
    assert (await service.fetch_weather_context("Hyderabad"))["meal_slot"] == "Dinner"
    assert get.await_count == 6


@pytest.mark.parametrize("failure", ["timeout", "missing", "code", "stale", "rate", "invalid"])
async def test_unverified(provider, failure):
    get, data = provider
    if failure == "timeout":
        get.side_effect = httpx.ReadTimeout("test")
    else:
        data["current"].update({"missing": {"temperature_2m": None}, "code": {"weather_code": 100},
                                "stale": {"time": "2000-01-01T00:00"}}.get(failure, {}))
        get.return_value = httpx.Response(429 if failure == "rate" else 200,
                                         json=[] if failure == "invalid" else data,
                                         request=httpx.Request("GET", "https://example.org"))
    result = await service.fetch_weather_context("Delhi")
    assert not result["available"] and result["temperature_c"] is None
    assert get.await_count == (2 if failure == "timeout" else 1)


@pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Disposable database only")
@pytest.mark.integration
@pytest.mark.parametrize("available", [True, False])
async def test_weather_production(monkeypatch, available):
    prompt = ("Considering the current weather in Hyderabad and the time of day, recommend three suitable "
              "dishes under ₹400 including delivery and GST. Explain why each dish is suitable. "
              "Respect my peanut allergy. Do not modify my cart.")
    current = AsyncMock(return_value=dict(available=True, sky="rain", temperature_c=21,
                                         condition="rainy", observed_at="2026-12-27T19:15"))
    if not available:
        current.side_effect = httpx.ReadTimeout("test")
    monkeypatch.setattr(service, "_weather_cache", {})
    monkeypatch.setattr(service, "_current", current)
    auth = await token("Hyderabad", "veg", ["peanut"], 900)
    async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
            base_url=os.environ["TEST_BACKEND_URL"], headers={"Authorization": "Bearer " + auth}) as client:
        db = mongo[os.environ["MONGODB_DB_NAME"]]
        user = (await client.get("/api/profile")).json()
        before = await db.carts.find_one({"user_id": user["id"]})
        client_fixture(monkeypatch, [completion("Please specify a restaurant.")])
        result = await run_genie_turn(db, user, prompt, bearer_token=auth)
        current.assert_awaited_once_with("Hyderabad")
        assert [t["tool_name"] for t in result["tool_trace"]] == ["search_restaurants"], result["reply"]
        assert len(result["restaurants"]) == 3
        assert ("21°C" if available else "couldn\'t verify") in result["reply"]
        for restaurant in result["restaurants"]:
            dish, = restaurant["matching_dishes"]
            assert dish["estimated_total"] <= 400 and "peanut" not in dish["allergens"] and dish["veg_type"] == "veg"
            assert "- **" + dish["name"] + "**" in result["reply"]
        assert before == await db.carts.find_one({"user_id": user["id"]})
