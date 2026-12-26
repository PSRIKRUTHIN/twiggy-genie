# """Open-Meteo contract and weather-aware read-only chat."""
# import os
# from datetime import datetime, timedelta, timezone
# from unittest.mock import AsyncMock

# import httpx
# import pytest
# from pymongo import AsyncMongoClient

# from backend.agents.genie_agent import run_genie_turn
# from backend.services import recommendations as service
# from backend.tests.test_completion import client_fixture, completion
# from backend.tests.test_ordering_eval import token

# pytestmark = pytest.mark.asyncio


# @pytest.fixture
# def provider(monkeypatch):
#     monkeypatch.setattr(service, "_weather_cache", {})
#     now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
#     data = {"utc_offset_seconds": 19800, "current_units": {"temperature_2m": "°C"},
#             "current": {"temperature_2m": 23, "weather_code": 3, "time": now.isoformat(timespec="minutes")}}
#     get = AsyncMock(return_value=httpx.Response(200, json=data, request=httpx.Request("GET", "https://example.org")))
#     monkeypatch.setattr(httpx.AsyncClient, "get", get)
#     return get, data


# async def test_city_cache(provider, monkeypatch):
#     get, _ = provider
#     for city, coords in service.CITY_DEFAULT_COORDS.items():
#         result = await service.fetch_weather_context(city)
#         assert result["sky"] == "overcast" and result["temperature_c"] == 23
#         params = get.await_args.kwargs["params"]
#         assert params["timezone"] == "Asia/Kolkata"
#         assert (params["latitude"], params["longitude"]) == coords
#     monkeypatch.setattr(service, "get_meal_slot", lambda: "Dinner")
#     assert (await service.fetch_weather_context("Hyderabad"))["meal_slot"] == "Dinner"
#     assert get.await_count == 6


# @pytest.mark.parametrize("failure", ["timeout", "missing", "code", "stale", "rate", "invalid"])
# async def test_unverified(provider, failure):
#     get, data = provider
#     if failure == "timeout":
#         get.side_effect = httpx.ReadTimeout("test")
#     else:
#         data["current"].update({"missing": {"temperature_2m": None}, "code": {"weather_code": 100},
#                                 "stale": {"time": "2000-01-01T00:00"}}.get(failure, {}))
#         get.return_value = httpx.Response(429 if failure == "rate" else 200,
#                                          json=[] if failure == "invalid" else data,
#                                          request=httpx.Request("GET", "https://example.org"))
#     result = await service.fetch_weather_context("Delhi")
#     assert not result["available"] and result["temperature_c"] is None
#     assert get.await_count == (2 if failure == "timeout" else 1)


# @pytest.mark.skipif(os.getenv("TWIGGY_ISOLATED") != "1", reason="Disposable database only")
# @pytest.mark.integration
# @pytest.mark.parametrize("available", [True, False])
# async def test_weather_production(monkeypatch, available):
#     prompt = ("Considering the current weather in Hyderabad and the time of day, recommend three suitable "
#               "dishes under ₹400 including delivery and GST. Explain why each dish is suitable. "
#               "Respect my peanut allergy. Do not modify my cart.")
#     current = AsyncMock(return_value=dict(available=True, sky="rain", temperature_c=21,
#                                          condition="rainy", observed_at="2026-12-27T19:15"))
#     if not available:
#         current.side_effect = httpx.ReadTimeout("test")
#     monkeypatch.setattr(service, "_weather_cache", {})
#     monkeypatch.setattr(service, "_current", current)
#     auth = await token("Hyderabad", "veg", ["peanut"], 900)
#     async with AsyncMongoClient(os.environ["MONGODB_URI"]) as mongo, httpx.AsyncClient(
#             base_url=os.environ["TEST_BACKEND_URL"], headers={"Authorization": "Bearer " + auth}) as client:
#         db = mongo[os.environ["MONGODB_DB_NAME"]]
#         user = (await client.get("/api/profile")).json()
#         before = await db.carts.find_one({"user_id": user["id"]})
#         client_fixture(monkeypatch, [completion("Please specify a restaurant.")])
#         result = await run_genie_turn(db, user, prompt, bearer_token=auth)
#         current.assert_awaited_once_with("Hyderabad")
#         assert [t["tool_name"] for t in result["tool_trace"]] == ["search_restaurants"], result["reply"]
#         assert len(result["restaurants"]) == 3
#         assert ("21°C" if available else "couldn\'t verify") in result["reply"]
#         for restaurant in result["restaurants"]:
#             dish, = restaurant["matching_dishes"]
#             assert dish["estimated_total"] <= 400 and "peanut" not in dish["allergens"] and dish["veg_type"] == "veg"
#             assert "- **" + dish["name"] + "**" in result["reply"]
#         assert before == await db.carts.find_one({"user_id": user["id"]})



"""Weather provider contracts and weather-aware read-only chat."""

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


# ============================================================
# TEST ISOLATION
# ============================================================

@pytest.fixture(autouse=True)
def reset_weather_state(monkeypatch):

    monkeypatch.setattr(service, "_weather_cache", {})
    monkeypatch.setattr(service, "_weather_locks", {})

    monkeypatch.setattr(
        service,
        "_provider_blocked_until",
        {
            "Open-Meteo": 0.0,
            "WeatherAPI": 0.0,
        },
    )

    # Never use real API credentials in mocked tests.
    monkeypatch.delenv(
        "WEATHERAPI_KEY",
        raising=False,
    )


def make_response(status, data):

    return httpx.Response(
        status,
        json=data,
        request=httpx.Request(
            "GET",
            "https://example.org",
        ),
    )


@pytest.fixture
def provider(monkeypatch):

    now = datetime.now(
        timezone(timedelta(hours=5, minutes=30))
    )

    data = {
        "utc_offset_seconds": 19800,
        "current_units": {
            "temperature_2m": "°C",
        },
        "current": {
            "temperature_2m": 23,
            "weather_code": 3,
            "time": now.isoformat(timespec="minutes"),
        },
    }

    get = AsyncMock(
        return_value=make_response(200, data)
    )

    monkeypatch.setattr(
        httpx.AsyncClient,
        "get",
        get,
    )

    return get, data


@pytest.fixture
def weatherapi_data():

    return {
        "current": {
            "temp_c": 22,
            "condition": {
                "text": "Light rain",
            },
            "last_updated_epoch": int(
                datetime.now(timezone.utc).timestamp()
            ),
        },
    }


# ============================================================
# OPEN-METEO AND CACHE TESTS
# ============================================================

async def test_city_cache(provider, monkeypatch):

    get, _ = provider

    for city, coords in service.CITY_DEFAULT_COORDS.items():

        result = await service.fetch_weather_context(city)

        assert result["available"] is True
        assert result["sky"] == "overcast"
        assert result["temperature_c"] == 23
        assert result["source"] == "Open-Meteo"

        params = get.await_args.kwargs["params"]

        assert params["timezone"] == "Asia/Kolkata"

        assert (
            params["latitude"],
            params["longitude"],
        ) == coords

    monkeypatch.setattr(
        service,
        "get_meal_slot",
        lambda: "Dinner",
    )

    result = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert result["meal_slot"] == "Dinner"

    assert get.await_count == len(
        service.CITY_DEFAULT_COORDS
    )


# ============================================================
# INVALID WEATHER TESTS
# ============================================================

@pytest.mark.parametrize(
    "failure",
    [
        "timeout",
        "missing",
        "code",
        "stale",
        "rate",
        "invalid",
    ],
)
async def test_unverified(provider, failure):

    get, data = provider

    if failure == "timeout":

        get.side_effect = httpx.ReadTimeout("test")

    else:

        data["current"].update(
            {
                "missing": {
                    "temperature_2m": None,
                },
                "code": {
                    "weather_code": 100,
                },
                "stale": {
                    "time": "2000-01-01T00:00",
                },
            }.get(failure, {})
        )

        get.return_value = make_response(
            429 if failure == "rate" else 200,
            [] if failure == "invalid" else data,
        )

    result = await service.fetch_weather_context(
        "Delhi"
    )

    assert result["available"] is False
    assert result["temperature_c"] is None
    assert result["condition"] == "unavailable"

    # Updated service makes one request before fallback.
    assert get.await_count == 1


# ============================================================
# WEATHERAPI FALLBACK TESTS
# ============================================================

async def test_weatherapi_fallback_rate_limit(
    provider,
    weatherapi_data,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    get.side_effect = [
        make_response(429, {}),
        make_response(200, weatherapi_data),
    ]

    result = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert result["available"] is True
    assert result["source"] == "WeatherAPI"
    assert result["temperature_c"] == 22
    assert result["condition"] == "rainy"

    assert get.await_count == 2

    assert "api.open-meteo.com" in (
        get.await_args_list[0].args[0]
    )

    assert "api.weatherapi.com" in (
        get.await_args_list[1].args[0]
    )


async def test_weatherapi_fallback_timeout(
    provider,
    weatherapi_data,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    get.side_effect = [
        httpx.ReadTimeout("test timeout"),
        make_response(200, weatherapi_data),
    ]

    result = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert result["available"] is True
    assert result["source"] == "WeatherAPI"
    assert result["temperature_c"] == 22
    assert get.await_count == 2


async def test_both_providers_fail(
    provider,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    get.side_effect = [
        make_response(429, {}),
        make_response(503, {}),
    ]

    result = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert result["available"] is False
    assert result["temperature_c"] is None
    assert result["condition"] == "unavailable"
    assert get.await_count == 2


async def test_weatherapi_invalid_temperature(
    provider,
    weatherapi_data,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    weatherapi_data["current"]["temp_c"] = 999

    get.side_effect = [
        make_response(429, {}),
        make_response(200, weatherapi_data),
    ]

    result = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert result["available"] is False
    assert result["temperature_c"] is None
    assert get.await_count == 2


async def test_weatherapi_stale_observation(
    provider,
    weatherapi_data,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    weatherapi_data["current"][
        "last_updated_epoch"
    ] = int(
        (
            datetime.now(timezone.utc)
            - timedelta(hours=2)
        ).timestamp()
    )

    get.side_effect = [
        make_response(429, {}),
        make_response(200, weatherapi_data),
    ]

    result = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert result["available"] is False
    assert result["temperature_c"] is None
    assert get.await_count == 2


# ============================================================
# COOLDOWN AND FALLBACK CACHE TESTS
# ============================================================

async def test_provider_cooldown(
    provider,
    weatherapi_data,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    get.side_effect = [
        make_response(429, {}),
        make_response(200, weatherapi_data),
        make_response(200, weatherapi_data),
    ]

    first = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert first["source"] == "WeatherAPI"

    assert (
        service._provider_blocked_until["Open-Meteo"]
        > service.time.monotonic()
    )

    second = await service.fetch_weather_context(
        "Delhi"
    )

    assert second["source"] == "WeatherAPI"

    # Open-Meteo should be skipped for the second city.
    assert get.await_count == 3

    assert "api.weatherapi.com" in (
        get.await_args_list[2].args[0]
    )


async def test_weatherapi_cache(
    provider,
    weatherapi_data,
    monkeypatch,
):

    get, _ = provider

    monkeypatch.setenv(
        "WEATHERAPI_KEY",
        "mock-test-key",
    )

    get.side_effect = [
        make_response(429, {}),
        make_response(200, weatherapi_data),
    ]

    first = await service.fetch_weather_context(
        "Hyderabad"
    )

    second = await service.fetch_weather_context(
        "Hyderabad"
    )

    assert first["available"] is True
    assert second["available"] is True
    assert first["source"] == "WeatherAPI"
    assert second["source"] == "WeatherAPI"

    assert (
        first["temperature_c"]
        == second["temperature_c"]
    )

    assert get.await_count == 2


async def test_unknown_city(provider):

    get, _ = provider

    result = await service.fetch_weather_context(
        "Unknown City"
    )

    assert result["available"] is False
    assert get.await_count == 0


# ============================================================
# EXISTING PRODUCTION INTEGRATION TESTS
# ============================================================

@pytest.mark.skipif(
    os.getenv("TWIGGY_ISOLATED") != "1",
    reason="Disposable database only",
)
@pytest.mark.integration
@pytest.mark.parametrize("available", [True, False])
async def test_weather_production(
    monkeypatch,
    available,
):

    prompt = (
        "Considering the current weather in Hyderabad "
        "and the time of day, recommend three suitable "
        "dishes under ₹400 including delivery and GST. "
        "Explain why each dish is suitable. "
        "Respect my peanut allergy. "
        "Do not modify my cart."
    )

    current = AsyncMock(
        return_value=dict(
            available=True,
            sky="rain",
            temperature_c=21,
            condition="rainy",
            source="Open-Meteo",
            observed_at=datetime.now(
                timezone(
                    timedelta(hours=5, minutes=30)
                )
            ).isoformat(timespec="minutes"),
        )
    )

    if not available:
        current.side_effect = httpx.ReadTimeout("test")

    monkeypatch.setattr(
        service,
        "_current",
        current,
    )

    monkeypatch.setattr(
        service,
        "_weatherapi_current",
        AsyncMock(return_value=None),
    )

    auth = await token(
        "Hyderabad",
        "veg",
        ["peanut"],
        900,
    )

    async with AsyncMongoClient(
        os.environ["MONGODB_URI"]
    ) as mongo, httpx.AsyncClient(
        base_url=os.environ["TEST_BACKEND_URL"],
        headers={
            "Authorization": "Bearer " + auth,
        },
    ) as client:

        db = mongo[
            os.environ["MONGODB_DB_NAME"]
        ]

        user = (
            await client.get("/api/profile")
        ).json()

        before = await db.carts.find_one(
            {"user_id": user["id"]}
        )

        client_fixture(
            monkeypatch,
            [completion("Please specify a restaurant.")],
        )

        result = await run_genie_turn(
            db,
            user,
            prompt,
            bearer_token=auth,
        )

        current.assert_awaited_once_with(
            "Hyderabad"
        )

        assert [
            t["tool_name"]
            for t in result["tool_trace"]
        ] == ["search_restaurants"], result["reply"]

        assert len(result["restaurants"]) == 3

        assert (
            "21°C" if available else "couldn't verify"
        ) in result["reply"]

        for restaurant in result["restaurants"]:

            dish, = restaurant["matching_dishes"]

            assert dish["estimated_total"] <= 400
            assert "peanut" not in dish["allergens"]
            assert dish["veg_type"] == "veg"

            assert (
                "- **" + dish["name"] + "**"
            ) in result["reply"]

        assert before == await db.carts.find_one(
            {"user_id": user["id"]}
        )
