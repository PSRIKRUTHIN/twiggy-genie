"""Context-aware recommendations and safe preference memory service.

- Learns favorite restaurants, dishes, cuisines, and spice preferences strictly
  from the authenticated user's past orders.
- Always re-filters memory-based picks through CURRENT diet, allergen, and
  open-restaurant safety guardrails.
- Fetches optional live weather context via Open-Meteo (no API key required)
  with graceful deterministic fallback if unreachable.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
from pymongo.asynchronous.database import AsyncDatabase

from backend.models.entities import CITY_DEFAULT_COORDS
from backend.services.guardrails import evaluate_dish_safety


def get_meal_slot(hour_ist: Optional[int] = None) -> str:
    """Return human-readable meal context based on IST time of day."""
    if hour_ist is None:
        now_utc = datetime.now(timezone.utc)
        hour_ist = (now_utc.hour + 5 + (now_utc.minute + 30) // 60) % 24
    if 5 <= hour_ist < 11:
        return "Breakfast"
    if 11 <= hour_ist < 16:
        return "Lunch"
    if 16 <= hour_ist < 19:
        return "Evening Snacks"
    if 19 <= hour_ist < 23:
        return "Dinner"
    return "Late Night"


_SKY = {
    0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "rime fog",
    **dict.fromkeys((51, 53, 55), "drizzle"),
    **dict.fromkeys((56, 57), "freezing drizzle"),
    **dict.fromkeys((61, 63, 65), "rain"),
    **dict.fromkeys((66, 67), "freezing rain"),
    **dict.fromkeys((71, 73, 75, 77, 85, 86), "snow"),
    **dict.fromkeys((80, 81, 82), "rain showers"),
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}
_IST = timezone(timedelta(hours=5, minutes=30))
_weather_cache = {}
_log = logging.getLogger(__name__)


async def _current(city):
    lat, lng = CITY_DEFAULT_COORDS[city]
    async with httpx.AsyncClient(timeout=2.5) as client:
        for attempt in range(2):
            try:
                response = await client.get("https://api.open-meteo.com/v1/forecast", params={
                    "latitude": lat, "longitude": lng, "current": "temperature_2m,weather_code",
                    "timezone": "Asia/Kolkata",
                })
                if response.status_code < 500 or attempt:
                    break
            except httpx.TransportError:
                if attempt:
                    raise
    response.raise_for_status()
    data = response.json()
    current = data["current"]
    temp, code = current["temperature_2m"], current["weather_code"]
    if (type(temp) not in (float, int) or not math.isfinite(temp) or not -90 <= temp <= 60
            or type(code) is not int or code not in _SKY or data["utc_offset_seconds"] != 19800
            or data["current_units"]["temperature_2m"] != "°C"):
        raise ValueError("Invalid weather data")
    observed = datetime.fromisoformat(current["time"])
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=_IST)
    age = (datetime.now(_IST) - observed).total_seconds()
    if not -300 <= age <= 1800:
        raise ValueError("Stale weather")
    condition = ("rainy" if 51 <= code <= 67 or code in (80, 81, 82, 95, 96, 99)
                 else "cool" if temp <= 18 or _SKY[code] == "snow"
                 else "hot" if temp >= 32 else "pleasant")
    return dict(available=True, temperature_c=temp, condition=condition, sky=_SKY[code],
                observed_at=observed.astimezone(_IST).strftime("%Y-%m-%dT%H:%M"))


async def fetch_weather_context(city: str) -> Dict[str, Any]:
    """Cache city-level observations only. Recompute the IST meal period on each read."""
    fallback = dict(available=False, temperature_c=None, condition="unavailable")
    slot = get_meal_slot()
    if city not in CITY_DEFAULT_COORDS:
        return dict(fallback, meal_slot=slot)
    expires, result = _weather_cache.get(city, (0, None))
    if expires <= time.monotonic():
        try:
            result = await asyncio.wait_for(_current(city), timeout=5)
        except Exception as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            _log.warning("Open-Meteo unavailable (%s, HTTP %s)", type(exc).__name__, status)
            result = fallback
        _weather_cache[city] = (time.monotonic() + (300 if result["available"] else 20), result)
    return dict(result, city=city, meal_slot=slot,
                suggestion_hint=f"Great time for {slot.lower()} favourites.")


async def build_preference_memory(
    db: AsyncDatabase,
    user: Dict[str, Any],
) -> Dict[str, Any]:
    """Summarize past order preferences while enforcing current diet & allergen safety."""
    user_id = user["id"]
    orders = (
        await db.orders.find(
            {"user_id": user_id, "status": {"$ne": "CANCELLED"}},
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
            rest_names[rid] = order.get("restaurant_name", rid)
        for item in order.get("items", []):
            did = item.get("dish_id")
            if did:
                dish_counter[did] += 1
            if "spice_level" in item and item["spice_level"] is not None:
                spice_values.append(int(item["spice_level"]))

    # Re-fetch candidate dishes and filter through CURRENT safety guardrails
    top_dish_ids = [did for did, _ in dish_counter.most_common(12)]
    live_dishes = await db.dishes.find({"id": {"$in": top_dish_ids}}).to_list(length=12)
    live_dish_map = {d["id"]: d for d in live_dishes}

    rest_ids = list({d["restaurant_id"] for d in live_dishes})
    live_rests = await db.restaurants.find({"id": {"$in": rest_ids}}).to_list(length=20)
    live_rest_map = {r["id"]: r for r in live_rests}

    safe_favorites: List[Dict[str, Any]] = []
    for did, count in dish_counter.most_common(12):
        if count < 2:
            continue
        dish = live_dish_map.get(did)
        if not dish:
            continue
        rest = live_rest_map.get(dish["restaurant_id"], {})
        safety = evaluate_dish_safety(
            dish,
            diet=user.get("diet", "veg"),
            user_allergens=user.get("allergens", []),
            restaurant_is_open=bool(rest.get("is_open", False)),
        )
        if safety.allowed:
            safe_favorites.append(
                {
                    "dish_id": dish["id"],
                    "dish_name": dish["name"],
                    "restaurant_id": dish["restaurant_id"],
                    "restaurant_name": rest.get("name", ""),
                    "price": float(dish["price"]),
                    "times_ordered": count,
                }
            )

    usual_order = None
    for order in orders:
        rid = order.get("restaurant_id")
        rest = await db.restaurants.find_one({"id": rid})
        if not rest or not rest.get("is_open", False):
            continue
        all_safe = True
        for item in order.get("items", []):
            dish = await db.dishes.find_one({"id": item.get("dish_id")})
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
                    {"dish_id": it["dish_id"], "dish_name": it["dish_name"], "quantity": it["quantity"]}
                    for it in order.get("items", [])
                ],
                "total": float(order.get("total", 0.0)),
            }
            break

    avg_spice = round(sum(spice_values) / len(spice_values)) if spice_values else None
    return {
        "has_history": True,
        "total_orders": len(orders),
        "favorite_restaurants": [
            {"restaurant_id": rid, "name": rest_names.get(rid, rid), "orders": cnt}
            for rid, cnt in rest_counter.most_common(5) if cnt >= 2
        ],
        "favorite_dishes": safe_favorites[:6],
        "preferred_spice_level": avg_spice,
        "usual_order": usual_order,
    }
