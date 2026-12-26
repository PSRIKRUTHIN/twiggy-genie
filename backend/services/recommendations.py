# """Context-aware recommendations and safe preference memory service.

# - Learns favorite restaurants, dishes, cuisines, and spice preferences strictly
#   from the authenticated user's past orders.
# - Always re-filters memory-based picks through CURRENT diet, allergen, and
#   open-restaurant safety guardrails.
# - Fetches optional live weather context via Open-Meteo (no API key required)
#   with graceful deterministic fallback if unreachable.
# """

# from __future__ import annotations

# import os
# import asyncio
# import logging
# import math
# import time
# from collections import Counter
# from datetime import datetime, timedelta, timezone
# from typing import Any, Dict, List, Optional

# import httpx
# from pymongo.asynchronous.database import AsyncDatabase

# from backend.models.entities import CITY_DEFAULT_COORDS
# from backend.services.guardrails import evaluate_dish_safety


# def get_meal_slot(hour_ist: Optional[int] = None) -> str:
#     """Return human-readable meal context based on IST time of day."""
#     if hour_ist is None:
#         now_utc = datetime.now(timezone.utc)
#         hour_ist = (now_utc.hour + 5 + (now_utc.minute + 30) // 60) % 24
#     if 5 <= hour_ist < 11:
#         return "Breakfast"
#     if 11 <= hour_ist < 16:
#         return "Lunch"
#     if 16 <= hour_ist < 19:
#         return "Evening Snacks"
#     if 19 <= hour_ist < 23:
#         return "Dinner"
#     return "Late Night"


# _SKY = {
#     0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
#     45: "fog", 48: "rime fog",
#     **dict.fromkeys((51, 53, 55), "drizzle"),
#     **dict.fromkeys((56, 57), "freezing drizzle"),
#     **dict.fromkeys((61, 63, 65), "rain"),
#     **dict.fromkeys((66, 67), "freezing rain"),
#     **dict.fromkeys((71, 73, 75, 77, 85, 86), "snow"),
#     **dict.fromkeys((80, 81, 82), "rain showers"),
#     95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
# }
# _IST = timezone(timedelta(hours=5, minutes=30))
# _weather_cache = {}
# _log = logging.getLogger(__name__)


# async def _current(city):
#     lat, lng = CITY_DEFAULT_COORDS[city]
#     async with httpx.AsyncClient(timeout=2.5) as client:
#         for attempt in range(2):
#             try:
#                 response = await client.get("https://api.open-meteo.com/v1/forecast", params={
#                     "latitude": lat, "longitude": lng, "current": "temperature_2m,weather_code",
#                     "timezone": "Asia/Kolkata",
#                 })
#                 if response.status_code < 500 or attempt:
#                     break
#             except httpx.TransportError:
#                 if attempt:
#                     raise
#     response.raise_for_status()
#     data = response.json()
#     current = data["current"]
#     temp, code = current["temperature_2m"], current["weather_code"]
#     if (type(temp) not in (float, int) or not math.isfinite(temp) or not -90 <= temp <= 60
#             or type(code) is not int or code not in _SKY or data["utc_offset_seconds"] != 19800
#             or data["current_units"]["temperature_2m"] != "°C"):
#         raise ValueError("Invalid weather data")
#     observed = datetime.fromisoformat(current["time"])
#     if observed.tzinfo is None:
#         observed = observed.replace(tzinfo=_IST)
#     age = (datetime.now(_IST) - observed).total_seconds()
#     if not -300 <= age <= 1800:
#         raise ValueError("Stale weather")
#     condition = ("rainy" if 51 <= code <= 67 or code in (80, 81, 82, 95, 96, 99)
#                  else "cool" if temp <= 18 or _SKY[code] == "snow"
#                  else "hot" if temp >= 32 else "pleasant")
#     return dict(available=True, temperature_c=temp, condition=condition, sky=_SKY[code],
#                 observed_at=observed.astimezone(_IST).strftime("%Y-%m-%dT%H:%M"))


# async def fetch_weather_context(city: str) -> Dict[str, Any]:
#     """Cache city-level observations only. Recompute the IST meal period on each read."""
#     fallback = dict(available=False, temperature_c=None, condition="unavailable")
#     slot = get_meal_slot()
#     if city not in CITY_DEFAULT_COORDS:
#         return dict(fallback, meal_slot=slot)
#     expires, result = _weather_cache.get(city, (0, None))
#     if expires <= time.monotonic():
#         try:
#             result = await asyncio.wait_for(_current(city), timeout=5)
#         except Exception as exc:
#             status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
#             _log.warning("Open-Meteo unavailable (%s, HTTP %s)", type(exc).__name__, status)
#             result = fallback
#         _weather_cache[city] = (time.monotonic() + (300 if result["available"] else 20), result)
#     return dict(result, city=city, meal_slot=slot,
#                 suggestion_hint=f"Great time for {slot.lower()} favourites.")


# async def build_preference_memory(
#     db: AsyncDatabase,
#     user: Dict[str, Any],
# ) -> Dict[str, Any]:
#     """Summarize past order preferences while enforcing current diet & allergen safety."""
#     user_id = user["id"]
#     orders = (
#         await db.orders.find(
#             {"user_id": user_id, "status": {"$ne": "CANCELLED"}},
#             sort=[("placed_at", -1)],
#             limit=30,
#         )
#         .to_list(length=30)
#     )
#     if not orders:
#         return {
#             "has_history": False,
#             "total_orders": 0,
#             "favorite_restaurants": [],
#             "favorite_dishes": [],
#             "preferred_spice_level": None,
#             "usual_order": None,
#         }

#     rest_counter: Counter[str] = Counter()
#     rest_names: Dict[str, str] = {}
#     dish_counter: Counter[str] = Counter()
#     spice_values: List[int] = []

#     for order in orders:
#         rid = order.get("restaurant_id")
#         if rid:
#             rest_counter[rid] += 1
#             rest_names[rid] = order.get("restaurant_name", rid)
#         for item in order.get("items", []):
#             did = item.get("dish_id")
#             if did:
#                 dish_counter[did] += 1
#             if "spice_level" in item and item["spice_level"] is not None:
#                 spice_values.append(int(item["spice_level"]))

#     # Re-fetch candidate dishes and filter through CURRENT safety guardrails
#     top_dish_ids = [did for did, _ in dish_counter.most_common(12)]
#     live_dishes = await db.dishes.find({"id": {"$in": top_dish_ids}}).to_list(length=12)
#     live_dish_map = {d["id"]: d for d in live_dishes}

#     rest_ids = list({d["restaurant_id"] for d in live_dishes})
#     live_rests = await db.restaurants.find({"id": {"$in": rest_ids}}).to_list(length=20)
#     live_rest_map = {r["id"]: r for r in live_rests}

#     safe_favorites: List[Dict[str, Any]] = []
#     for did, count in dish_counter.most_common(12):
#         if count < 2:
#             continue
#         dish = live_dish_map.get(did)
#         if not dish:
#             continue
#         rest = live_rest_map.get(dish["restaurant_id"], {})
#         safety = evaluate_dish_safety(
#             dish,
#             diet=user.get("diet", "veg"),
#             user_allergens=user.get("allergens", []),
#             restaurant_is_open=bool(rest.get("is_open", False)),
#         )
#         if safety.allowed:
#             safe_favorites.append(
#                 {
#                     "dish_id": dish["id"],
#                     "dish_name": dish["name"],
#                     "restaurant_id": dish["restaurant_id"],
#                     "restaurant_name": rest.get("name", ""),
#                     "price": float(dish["price"]),
#                     "times_ordered": count,
#                 }
#             )

#     usual_order = None
#     for order in orders:
#         rid = order.get("restaurant_id")
#         rest = await db.restaurants.find_one({"id": rid})
#         if not rest or not rest.get("is_open", False):
#             continue
#         all_safe = True
#         for item in order.get("items", []):
#             dish = await db.dishes.find_one({"id": item.get("dish_id")})
#             if not dish:
#                 all_safe = False
#                 break
#             safety = evaluate_dish_safety(
#                 dish,
#                 diet=user.get("diet", "veg"),
#                 user_allergens=user.get("allergens", []),
#                 restaurant_is_open=True,
#             )
#             if not safety.allowed:
#                 all_safe = False
#                 break
#         if all_safe:
#             usual_order = {
#                 "order_id": order["id"],
#                 "restaurant_id": rid,
#                 "restaurant_name": rest["name"],
#                 "items": [
#                     {"dish_id": it["dish_id"], "dish_name": it["dish_name"], "quantity": it["quantity"]}
#                     for it in order.get("items", [])
#                 ],
#                 "total": float(order.get("total", 0.0)),
#             }
#             break

#     avg_spice = round(sum(spice_values) / len(spice_values)) if spice_values else None
#     return {
#         "has_history": True,
#         "total_orders": len(orders),
#         "favorite_restaurants": [
#             {"restaurant_id": rid, "name": rest_names.get(rid, rid), "orders": cnt}
#             for rid, cnt in rest_counter.most_common(5) if cnt >= 2
#         ],
#         "favorite_dishes": safe_favorites[:6],
#         "preferred_spice_level": avg_spice,
#         "usual_order": usual_order,
#     }



"""Context-aware recommendations and safe preference memory service.

- Learns preferences from authenticated users' past orders.
- Enforces current diet, allergen and restaurant safety guardrails.
- Uses Open-Meteo and WeatherAPI for live weather.
- Supports caching, rate-limit protection and graceful fallback.
"""

from __future__ import annotations

import os
import asyncio
import logging
import math
import time

from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional

import httpx
from pymongo.asynchronous.database import AsyncDatabase

from backend.models.entities import CITY_DEFAULT_COORDS
from backend.services.guardrails import evaluate_dish_safety


# ============================================================
# MEAL CONTEXT
# ============================================================

_IST = timezone(timedelta(hours=5, minutes=30))


def get_meal_slot(hour_ist: Optional[int] = None) -> str:
    """Return human-readable meal context based on IST."""

    if hour_ist is None:
        hour_ist = datetime.now(_IST).hour

    if 5 <= hour_ist < 11:
        return "Breakfast"

    if 11 <= hour_ist < 16:
        return "Lunch"

    if 16 <= hour_ist < 19:
        return "Evening Snacks"

    if 19 <= hour_ist < 23:
        return "Dinner"

    return "Late Night"


# ============================================================
# WEATHER CONFIGURATION
# ============================================================

_SKY = {
    0: "clear",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "rime fog",
    **dict.fromkeys((51, 53, 55), "drizzle"),
    **dict.fromkeys((56, 57), "freezing drizzle"),
    **dict.fromkeys((61, 63, 65), "rain"),
    **dict.fromkeys((66, 67), "freezing rain"),
    **dict.fromkeys((71, 73, 75, 77, 85, 86), "snow"),
    **dict.fromkeys((80, 81, 82), "rain showers"),
    95: "thunderstorm",
    96: "thunderstorm with hail",
    99: "thunderstorm with hail",
}

WEATHER_CACHE_TTL = 900
WEATHER_FAILURE_TTL = 60
WEATHER_RATE_LIMIT_TTL = 900
MAX_WEATHER_AGE = 1800

_weather_cache = {}
_weather_locks = {}

_provider_blocked_until = {
    "Open-Meteo": 0.0,
    "WeatherAPI": 0.0,
}

_log = logging.getLogger(__name__)

# Prevent API keys contained in HTTP request URLs
# from appearing in standard HTTP client logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


# ============================================================
# WEATHER VALIDATION
# ============================================================

def _validate_temperature(temp):
    if (
        type(temp) not in (int, float)
        or not math.isfinite(temp)
        or not -90 <= temp <= 60
    ):
        raise ValueError("Invalid weather temperature")


def _validate_observation(observed):
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=_IST)

    observed = observed.astimezone(_IST)

    age = (
        datetime.now(_IST) - observed
    ).total_seconds()

    if not -300 <= age <= MAX_WEATHER_AGE:
        raise ValueError("Stale weather observation")

    return observed


def _weather_condition(temp, sky):
    sky = sky.lower()

    if any(
        word in sky
        for word in (
            "rain",
            "drizzle",
            "thunder",
            "sleet",
        )
    ):
        return "rainy"

    if temp <= 18 or "snow" in sky:
        return "cool"

    if temp >= 32:
        return "hot"

    return "pleasant"


def _handle_rate_limit(provider, response):
    """Prevent repeated requests after HTTP 429."""

    if response.status_code != 429:
        return

    cooldown = WEATHER_RATE_LIMIT_TTL

    retry_after = response.headers.get(
        "Retry-After", ""
    ).strip()

    if retry_after.isdigit():
        cooldown = max(
            cooldown,
            int(retry_after),
        )

    elif retry_after:
        try:
            retry_date = parsedate_to_datetime(
                retry_after
            )

            if retry_date.tzinfo is None:
                retry_date = retry_date.replace(
                    tzinfo=timezone.utc
                )

            seconds = (
                retry_date
                - datetime.now(timezone.utc)
            ).total_seconds()

            cooldown = max(cooldown, seconds)

        except (ValueError, TypeError, OverflowError):
            pass

    _provider_blocked_until[provider] = max(
        _provider_blocked_until[provider],
        time.monotonic() + cooldown,
    )

    _log.warning(
        "%s rate limited. Cooldown: %s seconds",
        provider,
        int(cooldown),
    )


# ============================================================
# PRIMARY PROVIDER: OPEN-METEO
# ============================================================

async def _current(city):
    lat, lng = CITY_DEFAULT_COORDS[city]

    async with httpx.AsyncClient(
        timeout=4.0
    ) as client:

        response = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lng,
                "current": "temperature_2m,weather_code",
                "timezone": "Asia/Kolkata",
            },
        )

        _handle_rate_limit(
            "Open-Meteo",
            response,
        )

        response.raise_for_status()

    data = response.json()
    current = data["current"]

    temp = current["temperature_2m"]
    code = current["weather_code"]

    _validate_temperature(temp)

    if (
        type(code) is not int
        or code not in _SKY
        or data["utc_offset_seconds"] != 19800
        or data["current_units"]["temperature_2m"] != "°C"
    ):
        raise ValueError("Invalid Open-Meteo data")

    observed = _validate_observation(
        datetime.fromisoformat(
            current["time"]
        )
    )

    sky = _SKY[code]

    _log.info(
        "Weather retrieved successfully from Open-Meteo"
    )

    return {
        "available": True,
        "temperature_c": temp,
        "condition": _weather_condition(temp, sky),
        "sky": sky,
        "source": "Open-Meteo",
        "observed_at": observed.strftime(
            "%Y-%m-%dT%H:%M"
        ),
    }


# ============================================================
# SECONDARY PROVIDER: WEATHERAPI
# ============================================================

async def _weatherapi_current(city):
    api_key = os.getenv(
        "WEATHERAPI_KEY", ""
    ).strip()

    if not api_key:
        _log.warning(
            "WeatherAPI key not configured"
        )
        return None

    lat, lng = CITY_DEFAULT_COORDS[city]

    async with httpx.AsyncClient(
        timeout=4.0
    ) as client:

        response = await client.get(
            "https://api.weatherapi.com/v1/current.json",
            params={
                "key": api_key,
                "q": f"{lat},{lng}",
                "aqi": "no",
            },
        )

        _handle_rate_limit(
            "WeatherAPI",
            response,
        )

        response.raise_for_status()

    data = response.json()
    current = data["current"]

    temp = current["temp_c"]
    sky = current["condition"]["text"]

    _validate_temperature(temp)

    if not isinstance(sky, str) or not sky.strip():
        raise ValueError("Invalid weather condition")

    observed = _validate_observation(
        datetime.fromtimestamp(
            current["last_updated_epoch"],
            tz=timezone.utc,
        )
    )

    _log.info(
        "Weather retrieved successfully from WeatherAPI"
    )

    return {
        "available": True,
        "temperature_c": temp,
        "condition": _weather_condition(temp, sky),
        "sky": sky,
        "source": "WeatherAPI",
        "observed_at": observed.strftime(
            "%Y-%m-%dT%H:%M"
        ),
    }


# ============================================================
# WEATHER CONTEXT: CACHE AND AUTOMATIC FALLBACK
# ============================================================

async def fetch_weather_context(
    city: str,
) -> Dict[str, Any]:

    """Fetch validated weather with caching and fallback."""

    fallback = {
        "available": False,
        "temperature_c": None,
        "condition": "unavailable",
        "sky": None,
        "source": None,
        "observed_at": None,
    }

    if city not in CITY_DEFAULT_COORDS:
        return dict(
            fallback,
            meal_slot=get_meal_slot(),
        )

    lock = _weather_locks.setdefault(
        city,
        asyncio.Lock(),
    )

    async with lock:

        expires, result = _weather_cache.get(
            city,
            (0, None),
        )

        if expires <= time.monotonic():

            result = None

            providers = (
                ("Open-Meteo", _current),
                ("WeatherAPI", _weatherapi_current),
            )

            for provider, fetcher in providers:

                if (
                    time.monotonic()
                    < _provider_blocked_until[provider]
                ):
                    continue

                try:
                    result = await asyncio.wait_for(
                        fetcher(city),
                        timeout=5,
                    )

                    if result is not None:
                        break

                except Exception as exc:

                    status = (
                        exc.response.status_code
                        if isinstance(
                            exc, httpx.HTTPStatusError
                        )
                        else None
                    )

                    _log.warning(
                        "%s unavailable (%s, HTTP %s)",
                        provider,
                        type(exc).__name__,
                        status,
                    )

            if result is None:
                result = fallback

            if result["available"]:

                observed = datetime.fromisoformat(
                    result["observed_at"]
                ).replace(tzinfo=_IST)

                age = (
                    datetime.now(_IST) - observed
                ).total_seconds()

                ttl = max(
                    0,
                    min(
                        WEATHER_CACHE_TTL,
                        MAX_WEATHER_AGE - age,
                    ),
                )

            else:
                ttl = WEATHER_FAILURE_TTL

            _weather_cache[city] = (
                time.monotonic() + ttl,
                result,
            )

    slot = get_meal_slot()

    return dict(
        result,
        city=city,
        meal_slot=slot,
        suggestion_hint=(
            f"Great time for {slot.lower()} favourites."
        ),
    )


# ============================================================
# PREFERENCE MEMORY
# ============================================================

async def build_preference_memory(
    db: AsyncDatabase,
    user: Dict[str, Any],
) -> Dict[str, Any]:

    """Summarize past orders while enforcing current safety."""

    user_id = user["id"]

    orders = (
        await db.orders.find(
            {
                "user_id": user_id,
                "status": {"$ne": "CANCELLED"},
            },
            sort=[("placed_at", -1)],
            limit=30,
        )
        .to_list(length=30)
    )

    if not orders:
        return {
            "has_history": False,
            "total_orders": 0,
            "favorite_restaurants": [],
            "favorite_dishes": [],
            "preferred_spice_level": None,
            "usual_order": None,
        }

    rest_counter: Counter[str] = Counter()
    rest_names: Dict[str, str] = {}
    dish_counter: Counter[str] = Counter()
    spice_values: List[int] = []

    for order in orders:

        rid = order.get("restaurant_id")

        if rid:
            rest_counter[rid] += 1

            rest_names[rid] = order.get(
                "restaurant_name",
                rid,
            )

        for item in order.get("items", []):

            did = item.get("dish_id")

            if did:
                dish_counter[did] += 1

            if (
                "spice_level" in item
                and item["spice_level"] is not None
            ):
                spice_values.append(
                    int(item["spice_level"])
                )

    # Re-fetch dishes and enforce current safety guardrails.
    top_dish_ids = [
        did
        for did, _ in dish_counter.most_common(12)
    ]

    live_dishes = await db.dishes.find(
        {"id": {"$in": top_dish_ids}}
    ).to_list(length=12)

    live_dish_map = {
        d["id"]: d
        for d in live_dishes
    }

    rest_ids = list({
        d["restaurant_id"]
        for d in live_dishes
    })

    live_rests = await db.restaurants.find(
        {"id": {"$in": rest_ids}}
    ).to_list(length=20)

    live_rest_map = {
        r["id"]: r
        for r in live_rests
    }

    safe_favorites: List[Dict[str, Any]] = []

    for did, count in dish_counter.most_common(12):

        if count < 2:
            continue

        dish = live_dish_map.get(did)

        if not dish:
            continue

        rest = live_rest_map.get(
            dish["restaurant_id"],
            {},
        )

        safety = evaluate_dish_safety(
            dish,
            diet=user.get("diet", "veg"),
            user_allergens=user.get("allergens", []),
            restaurant_is_open=bool(
                rest.get("is_open", False)
            ),
        )

        if safety.allowed:

            safe_favorites.append({
                "dish_id": dish["id"],
                "dish_name": dish["name"],
                "restaurant_id": dish["restaurant_id"],
                "restaurant_name": rest.get("name", ""),
                "price": float(dish["price"]),
                "times_ordered": count,
            })

    usual_order = None

    for order in orders:

        rid = order.get("restaurant_id")

        rest = await db.restaurants.find_one(
            {"id": rid}
        )

        if not rest or not rest.get("is_open", False):
            continue

        all_safe = True

        for item in order.get("items", []):

            dish = await db.dishes.find_one(
                {"id": item.get("dish_id")}
            )

            if not dish:
                all_safe = False
                break

            safety = evaluate_dish_safety(
                dish,
                diet=user.get("diet", "veg"),
                user_allergens=user.get("allergens", []),
                restaurant_is_open=True,
            )

            if not safety.allowed:
                all_safe = False
                break

        if all_safe:

            usual_order = {
                "order_id": order["id"],
                "restaurant_id": rid,
                "restaurant_name": rest["name"],
                "items": [
                    {
                        "dish_id": it["dish_id"],
                        "dish_name": it["dish_name"],
                        "quantity": it["quantity"],
                    }
                    for it in order.get("items", [])
                ],
                "total": float(order.get("total", 0.0)),
            }

            break

    avg_spice = (
        round(sum(spice_values) / len(spice_values))
        if spice_values
        else None
    )

    return {
        "has_history": True,
        "total_orders": len(orders),
        "favorite_restaurants": [
            {
                "restaurant_id": rid,
                "name": rest_names.get(rid, rid),
                "orders": cnt,
            }
            for rid, cnt in rest_counter.most_common(5)
            if cnt >= 2
        ],
        "favorite_dishes": safe_favorites[:6],
        "preferred_spice_level": avg_spice,
        "usual_order": usual_order,
    }
