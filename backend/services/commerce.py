"""Core asynchronous commerce & group-ordering service backed by MongoDB Atlas.

Used identically by:
1. FastAPI REST routes (`/api/*`)
2. Official MCP Server tools (`/mcp`)
3. LangGraph Genie AI agent (via the shared MCP tools)
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, OperationFailure

from backend.config import get_settings
from backend.models.entities import CITY_DEFAULT_COORDS, ORDER_STAGE_OFFSETS_SECONDS, OrderStatus
from backend.services.confirmation import (
    invalidate_user_confirmations,
    issue_confirmation,
    release_confirmation_claim,
    verify_and_consume_confirmation,
)
from backend.services.eta import (
    calculate_delivery_fee,
    calculate_eta_minutes,
    calculate_taxes,
    haversine_km,
)
from backend.services.guardrails import (
    GuardrailViolationError,
    evaluate_dish_safety,
    requires_second_confirmation,
    sanitize_restaurant_for_llm,
    validate_budget,
    validate_quantity,
    validate_restaurant_open,
    validate_safe_text_query,
    validate_user_ownership,
)
from backend.services.simulator import compute_order_lifecycle, simulation_clock


def _user_coords(user: Dict[str, Any]) -> tuple[float, float]:
    lat = user.get("lat")
    lng = user.get("lng")
    if lat is not None and lng is not None:
        return float(lat), float(lng)
    city = user.get("city", "Bengaluru")
    return CITY_DEFAULT_COORDS.get(city, (12.9716, 77.5946))


def _resolve_effective_budget(
    user_budget: Optional[float],
    budget_override: Optional[float],
    active_request_budget: Optional[float] = None,
) -> Optional[float]:
    """Compute the minimum applicable budget and never allow overrides to raise the limit."""
    saved = float(user_budget) if user_budget is not None else None
    req_limit = float(active_request_budget) if active_request_budget is not None else None
    applicable_caps = [x for x in (saved, req_limit) if x is not None]
    ceiling = min(applicable_caps) if applicable_caps else None

    if budget_override is None:
        return ceiling
    override = float(budget_override)
    if override <= 0:
        raise GuardrailViolationError(
            "INVALID_BUDGET",
            "Budget override must be a positive amount.",
        )
    if ceiling is not None and override > ceiling:
        raise GuardrailViolationError(
            "BUDGET_OVERRIDE_EXCEEDS_LIMIT",
            (
                f"Requested budget override ₹{override:.2f} exceeds the active budget limit of ₹{ceiling:.2f}. "
                "Update your profile or clear your current request budget to raise it."
            ),
            {"requested_budget": override, "active_budget_limit": ceiling, "profile_budget": saved},
        )
    return override


async def _clear_stale_pending_confirmations(
    db: AsyncDatabase,
    user_id: str,
    *,
    session: Any = None,
) -> None:
    """Clear pending_confirmation_id across all conversations for a user."""
    await db.conversations.update_many(
        {"user_id": user_id, "pending_confirmation_id": {"$ne": None}},
        {"$set": {"pending_confirmation_id": None, "updated_at": datetime.now(timezone.utc)}},
        session=session,
    )


async def set_cart_active_budget(
    db: AsyncDatabase,
    user: Dict[str, Any],
    budget_limit: Optional[float],
) -> Optional[float]:
    """Persist the tightest active request budget on the user's cart document."""
    if budget_limit is None:
        return None
    user_id = user["id"]
    cart_doc = await db.carts.find_one({"user_id": user_id}, {"active_budget_limit": 1})
    existing_req = cart_doc.get("active_budget_limit") if cart_doc else None
    effective = _resolve_effective_budget(
        user.get("default_budget"),
        budget_limit,
        active_request_budget=existing_req,
    )
    if effective is not None and effective != existing_req:
        # A simultaneous turn cannot overwrite a tighter limit or reuse a preview.
        try:
            updated = await db.carts.find_one_and_update(
                {"user_id": user_id, "active_budget_limit": existing_req},
                {"$set": {"active_budget_limit": effective, "updated_at": datetime.now(timezone.utc)},
                 "$inc": {"version": 1},
                 "$setOnInsert": {"restaurant_id": None, "restaurant_name": None, "items": []}},
                upsert=cart_doc is None, return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            updated = None
        if not updated:
            raise GuardrailViolationError("CART_MODIFIED", "Your cart changed. Check the current limit before continuing.")
    return effective


def _is_write_conflict(exc: OperationFailure) -> bool:
    code = getattr(exc, "code", None)
    has_label = getattr(exc, "has_error_label", None)
    transient = bool(has_label("TransientTransactionError")) if callable(has_label) else False
    return code == 112 or transient


async def search_restaurants_and_dishes(
    db: AsyncDatabase,
    user: Dict[str, Any],
    *,
    city: Optional[str] = None,
    restaurant_name: Optional[str] = None,
    dish_name: Optional[str] = None,
    dish_category: Optional[str] = None,
    max_total: Optional[float] = None,
    portions: int = 1,
    cuisine: Optional[str] = None,
    veg_only: Optional[bool] = None,
    jain_only: Optional[bool] = None,
    exclude_allergens: Optional[List[str]] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    min_rating: Optional[float] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
    open_only: bool = True,
    limit: int = 12,
    include_untrusted_note: bool = False,
    dishes_per_restaurant: Optional[int] = 6,
) -> List[Dict[str, Any]]:
    """Search restaurants & dishes applying deterministic diet/allergen/ETA filtering."""
    settings = get_settings()
    user_lat, user_lng = _user_coords(user)
    user_diet = str(user.get("diet", "veg")).lower()
    merged_allergens = list(
        set([str(a).lower() for a in user.get("allergens", [])])
        | set([str(a).lower() for a in (exclude_allergens or [])])
    )

    cap = (await db.carts.find_one({"user_id": user["id"]}) or {}).get("active_budget_limit")
    budget = _resolve_effective_budget(user.get("default_budget"), None, cap)
    # Search may tighten the persisted cap, never raise it.
    if max_total is not None:
        budget = min(budget, max_total) if budget is not None else max_total
    portions = validate_quantity(portions, settings.max_item_quantity)
    city = city or user.get("city")
    rest_query: Dict[str, Any] = {}
    if city:
        safe_city = validate_safe_text_query(city)
        rest_query["city"] = {"$regex": f"^{safe_city}$", "$options": "i"}
    if restaurant_name:
        safe_rname = validate_safe_text_query(restaurant_name)
        rest_query["name"] = {"$regex": safe_rname, "$options": "i"}
    if cuisine:
        safe_cuisine = validate_safe_text_query(cuisine)
        rest_query["cuisine"] = {"$regex": safe_cuisine, "$options": "i"}
    if open_only:
        rest_query["is_open"] = True
    if min_rating is not None:
        rest_query["rating"] = {"$gte": float(min_rating)}

    restaurants = await db.restaurants.find(rest_query).to_list(length=200)
    if not restaurants:
        return []

    rest_map = {r["id"]: r for r in restaurants}
    rest_ids = list(rest_map.keys())

    # Build strict dish-level query honoring user diet & allergens
    dish_query: Dict[str, Any] = {"restaurant_id": {"$in": rest_ids}}
    if dish_name:
        safe_dname = validate_safe_text_query(dish_name)
        dish_query["name"] = {"$regex": safe_dname, "$options": "i"}

    if user_diet == "jain" or jain_only:
        dish_query["veg_type"] = "veg"
        dish_query["jain_friendly"] = True
    elif user_diet == "veg" or veg_only:
        dish_query["veg_type"] = "veg"
    elif user_diet == "eggetarian":
        dish_query["veg_type"] = {"$in": ["veg", "egg"]}

    if merged_allergens:
        dish_query["allergens"] = {"$nin": merged_allergens}

    price_filter: Dict[str, Any] = {}
    if min_price is not None:
        price_filter["$gte"] = float(min_price)
    if max_price is not None:
        price_filter["$lte"] = float(max_price)
    if price_filter:
        dish_query["price"] = price_filter

    spice_filter: Dict[str, Any] = {}
    if min_spice is not None:
        spice_filter["$gte"] = int(min_spice)
    if max_spice is not None:
        spice_filter["$lte"] = int(max_spice)
    if spice_filter:
        dish_query["spice_level"] = spice_filter

    if dish_category:
        from backend.services.categories import PATTERNS
        if dish_category not in PATTERNS:
            raise GuardrailViolationError("INVALID_CATEGORY", "Unknown dish category.")
        dish_query.setdefault("$and", []).append({"name": {"$regex": PATTERNS[dish_category], "$options": "i"}})
    candidate_dishes = await db.dishes.find(dish_query).to_list(length=None)

    dishes_by_rest: Dict[str, List[Dict[str, Any]]] = {}
    for dish in candidate_dishes:
        rest = rest_map.get(dish["restaurant_id"])
        if not rest:
            continue
        dist_km = haversine_km(user_lat, user_lng, float(rest["lat"]), float(rest["lng"]))
        eta_min = calculate_eta_minutes(
            int(dish.get("prep_minutes", 15)),
            dist_km,
            settings.delivery_speed_kmh,
            settings.delivery_pickup_buffer_minutes,
        )
        if max_eta_minutes is not None and eta_min > int(max_eta_minutes):
            continue

        safety = evaluate_dish_safety(
            dish,
            diet=user_diet,
            user_allergens=merged_allergens,
            restaurant_is_open=bool(rest.get("is_open", False)),
        )
        if not safety.allowed and open_only:
            continue

        price = float(dish["price"])
        subtotal = round(price * portions, 2)
        fee = calculate_delivery_fee(dist_km, subtotal)
        tax = calculate_taxes(subtotal)
        estimated = round(subtotal + fee + tax, 2)
        if budget is not None and estimated > budget:
            continue
        enriched = {
            "estimated_total": estimated,
            "delivery_fee": fee,
            "taxes": tax,
            "id": dish["id"],
            "restaurant_id": dish["restaurant_id"],
            "restaurant_name": rest["name"],
            "city": rest["city"],
            "cuisine": rest["cuisine"],
            "name": dish["name"],
            "veg_type": dish["veg_type"],
            "jain_friendly": bool(dish.get("jain_friendly", False)),
            "spice_level": int(dish.get("spice_level", 0)),
            "allergens": list(dish.get("allergens", [])),
            "price": float(dish["price"]),
            "prep_minutes": int(dish["prep_minutes"]),
            "rating": float(dish["rating"]),
            "eta_minutes": eta_min,
            "distance_km": dist_km,
            "is_restaurant_open": bool(rest.get("is_open", False)),
            "safety_compatible": safety.allowed,
            "safety_reasons": safety.reasons,
        }
        dishes_by_rest.setdefault(rest["id"], []).append(enriched)

    results: List[Dict[str, Any]] = []
    for rest in restaurants:
        matching = dishes_by_rest.get(rest["id"], [])
        has_dish_filters = any(
            v is not None and v is not False
            for v in (dish_name, dish_category, veg_only, jain_only, min_price, max_price, min_spice, max_spice, max_eta_minutes)
        )
        if (budget is not None or has_dish_filters or merged_allergens) and not matching:
            continue

        dist_km = haversine_km(user_lat, user_lng, float(rest["lat"]), float(rest["lng"]))
        best_eta = (
            min(d["eta_minutes"] for d in matching)
            if matching
            else calculate_eta_minutes(18, dist_km, settings.delivery_speed_kmh, settings.delivery_pickup_buffer_minutes)
        )
        if max_eta_minutes is not None and best_eta > int(max_eta_minutes):
            continue

        matching.sort(key=lambda d: (-d["rating"], d["price"]))
        safe_rest = sanitize_restaurant_for_llm(rest)
        safe_rest["distance_km"] = dist_km
        safe_rest["estimated_eta_minutes"] = best_eta
        safe_rest["matching_dishes"] = matching[:dishes_per_restaurant]
        if include_untrusted_note:
            safe_rest["untrusted_note"] = rest.get("description", "")
        results.append(safe_rest)

    results.sort(key=lambda r: (not r["is_open"], -r["rating"], r["estimated_eta_minutes"]))
    return results[: max(1, min(limit, 50))]


async def get_restaurant_menu(
    db: AsyncDatabase,
    user: Dict[str, Any],
    restaurant_id: str,
    *,
    include_incompatible: bool = True,
    include_untrusted_note: bool = False,
) -> Dict[str, Any]:
    """Fetch restaurant details and full menu with per-dish safety annotations."""
    settings = get_settings()
    rest = await db.restaurants.find_one({"id": restaurant_id})
    if not rest:
        raise GuardrailViolationError("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' not found.")

    user_lat, user_lng = _user_coords(user)
    dist_km = haversine_km(user_lat, user_lng, float(rest["lat"]), float(rest["lng"]))
    dishes = await db.dishes.find({"restaurant_id": restaurant_id}).sort("rating", -1).to_list(length=100)

    cap = (await db.carts.find_one({"user_id": user["id"]}) or {}).get("active_budget_limit")
    budget = _resolve_effective_budget(user.get("default_budget"), None, cap)
    menu_items: List[Dict[str, Any]] = []
    for dish in dishes:
        safety = evaluate_dish_safety(
            dish,
            diet=user.get("diet", "veg"),
            user_allergens=user.get("allergens", []),
            restaurant_is_open=bool(rest.get("is_open", False)),
        )
        if not include_incompatible and not safety.allowed:
            continue
        eta_min = calculate_eta_minutes(
            int(dish.get("prep_minutes", 15)),
            dist_km,
            settings.delivery_speed_kmh,
            settings.delivery_pickup_buffer_minutes,
        )
        price = float(dish["price"])
        fee = calculate_delivery_fee(dist_km, price)
        tax = calculate_taxes(price)
        estimated = round(price + fee + tax, 2)
        if not include_incompatible and budget is not None and estimated > budget:
            continue
        menu_items.append(
            {
                "estimated_total": estimated,
                "delivery_fee": fee,
                "taxes": tax,
                "id": dish["id"],
                "restaurant_id": dish["restaurant_id"],
                "restaurant_name": rest["name"],
                "city": rest["city"],
                "cuisine": rest["cuisine"],
                "name": dish["name"],
                "veg_type": dish["veg_type"],
                "jain_friendly": bool(dish.get("jain_friendly", False)),
                "spice_level": int(dish.get("spice_level", 0)),
                "allergens": list(dish.get("allergens", [])),
                "price": float(dish["price"]),
                "prep_minutes": int(dish["prep_minutes"]),
                "rating": float(dish["rating"]),
                "eta_minutes": eta_min,
                "distance_km": dist_km,
                "is_restaurant_open": bool(rest.get("is_open", False)),
                "safety_compatible": safety.allowed,
                "safety_reasons": safety.reasons,
            }
        )

    payload = sanitize_restaurant_for_llm(rest)
    payload["distance_km"] = dist_km
    payload["estimated_eta_minutes"] = (
        min(m["eta_minutes"] for m in menu_items) if menu_items else None
    )
    payload["dish_count"] = len(menu_items)
    payload["dishes"] = menu_items
    if include_untrusted_note:
        payload["untrusted_note"] = rest.get("description", "")
    return payload


async def build_cart_response(
    db: AsyncDatabase,
    user: Dict[str, Any],
    budget_override: Optional[float] = None,
    active_request_budget: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute live cart totals, ETA, budget status, and high-value confirmation flag."""
    settings = get_settings()
    user_id = user["id"]
    cart_doc = await db.carts.find_one({"user_id": user_id})
    stored_req = cart_doc.get("active_budget_limit") if cart_doc else None
    req_candidates = [float(x) for x in (stored_req, active_request_budget) if x is not None]
    merged_req = min(req_candidates) if req_candidates else None
    active_budget = _resolve_effective_budget(
        user.get("default_budget"),
        budget_override,
        active_request_budget=merged_req,
    )

    if not cart_doc or not cart_doc.get("items"):
        return {
            "user_id": user_id,
            "restaurant_id": None,
            "restaurant_name": None,
            "items": [],
            "item_count": 0,
            "subtotal": 0.0,
            "delivery_fee": 0.0,
            "taxes": 0.0,
            "total": 0.0,
            "estimated_eta_minutes": None,
            "distance_km": None,
            "version": int(cart_doc.get("version", 0)) if cart_doc else 0,
            "budget_limit": float(active_budget) if active_budget is not None else None,
            "within_budget": True,
            "requires_high_value_confirm": False,
            "is_simulated": True,
        }

    restaurant_id = cart_doc.get("restaurant_id")
    rest = await db.restaurants.find_one({"id": restaurant_id})
    dish_ids = [it["dish_id"] for it in cart_doc["items"]]
    dishes = await db.dishes.find({"id": {"$in": dish_ids}}).to_list(length=50)
    dish_map = {d["id"]: d for d in dishes}

    items: List[Dict[str, Any]] = []
    subtotal = 0.0
    max_prep = 0
    item_count = 0

    for entry in cart_doc["items"]:
        dish = dish_map.get(entry["dish_id"])
        if not dish or dish["restaurant_id"] != cart_doc["restaurant_id"]:
            raise GuardrailViolationError("DISH_NOT_FOUND", "An item is unavailable. Remove it or clear your cart.")
        qty = int(entry["quantity"])
        unit_price = float(dish["price"])
        line_total = round(unit_price * qty, 2)
        subtotal += line_total
        max_prep = max(max_prep, int(dish.get("prep_minutes", 15)))
        item_count += qty
        items.append(
            {
                "dish_id": dish["id"],
                "restaurant_id": dish["restaurant_id"],
                "restaurant_name": rest["name"] if rest else "",
                "dish_name": dish["name"],
                "veg_type": dish["veg_type"],
                "jain_friendly": bool(dish.get("jain_friendly", False)),
                "spice_level": int(dish.get("spice_level", 0)),
                "allergens": list(dish.get("allergens", [])),
                "unit_price": unit_price,
                "quantity": qty,
                "line_total": line_total,
                "prep_minutes": int(dish.get("prep_minutes", 15)),
            }
        )

    user_lat, user_lng = _user_coords(user)
    dist_km = (
        haversine_km(user_lat, user_lng, float(rest["lat"]), float(rest["lng"]))
        if rest
        else 3.0
    )
    delivery_fee = calculate_delivery_fee(dist_km, subtotal)
    taxes = calculate_taxes(subtotal)
    total = round(subtotal + delivery_fee + taxes, 2)
    eta_min = (
        calculate_eta_minutes(
            max_prep or 15,
            dist_km,
            settings.delivery_speed_kmh,
            settings.delivery_pickup_buffer_minutes,
        )
        if items
        else None
    )

    within_budget = True if active_budget is None else total <= float(active_budget)

    return {
        "user_id": user_id,
        "restaurant_id": restaurant_id,
        "restaurant_name": rest["name"] if rest else None,
        "items": items,
        "item_count": item_count,
        "subtotal": round(subtotal, 2),
        "delivery_fee": delivery_fee,
        "taxes": taxes,
        "total": total,
        "estimated_eta_minutes": eta_min,
        "distance_km": dist_km,
        "version": int(cart_doc.get("version", 1)),
        "budget_limit": float(active_budget) if active_budget is not None else None,
        "within_budget": within_budget,
        "requires_high_value_confirm": requires_second_confirmation(
            total, settings.high_value_threshold_inr
        ),
        "is_simulated": True,
    }


async def add_dish_to_cart(
    db: AsyncDatabase,
    user: Dict[str, Any],
    dish_id: str,
    quantity: int,
    *,
    replace_dish_id: Optional[str] = None,
    expected_version: Optional[int] = None,
    replace_other_restaurant: bool = False,
) -> Dict[str, Any]:
    """Add a dish to the user's cart after enforcing all safety guardrails."""
    settings = get_settings()
    qty = validate_quantity(quantity, settings.max_item_quantity)
    dish = await db.dishes.find_one({"id": dish_id})
    if not dish:
        raise GuardrailViolationError("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.")

    rest = await db.restaurants.find_one({"id": dish["restaurant_id"]})
    validate_restaurant_open(rest)

    safety = evaluate_dish_safety(
        dish,
        diet=user.get("diet", "veg"),
        user_allergens=user.get("allergens", []),
        restaurant_is_open=True,
    )
    if not safety.allowed:
        raise GuardrailViolationError(
            safety.codes[0] if safety.codes else "SAFETY_BLOCKED",
            " ".join(safety.reasons),
            {"dish_id": dish_id, "reasons": safety.reasons},
        )

    user_id = user["id"]
    now = datetime.now(timezone.utc)
    existing = await db.carts.find_one({"user_id": user_id})

    if expected_version is not None and (existing or {}).get("version", 0) != expected_version:
        raise GuardrailViolationError("CART_MODIFIED", "Cart changed. Review it first.")
    if replace_dish_id is not None:
        current = (existing or {}).get("items") or []
        if (expected_version is None or len(current) != 1 or current[0]["dish_id"] != replace_dish_id
                or current[0]["quantity"] != qty or rest.get("city") != user.get("city")):
            raise GuardrailViolationError("CART_MODIFIED", "Recheck the item before replacing it.")
        items = [{"dish_id": dish_id, "quantity": qty}]
    elif existing and existing.get("items") and existing.get("restaurant_id") != dish["restaurant_id"]:
        if not replace_other_restaurant:
            raise GuardrailViolationError(
                "RESTAURANT_CONFLICT",
                f"Your cart currently has items from {existing.get('restaurant_name', existing.get('restaurant_id'))}. Clear cart first or switch restaurant.",
                {"current_restaurant_id": existing.get("restaurant_id"), "new_restaurant_id": dish["restaurant_id"]},
            )
        items = [{"dish_id": dish_id, "quantity": qty}]
    elif existing and existing.get("items"):
        items = list(existing["items"])
        found = False
        for it in items:
            if it["dish_id"] == dish_id:
                new_qty = validate_quantity(int(it["quantity"]) + qty, settings.max_item_quantity)
                it["quantity"] = new_qty
                found = True
                break
        if not found:
            items.append({"dish_id": dish_id, "quantity": qty})
    else:
        items = [{"dish_id": dish_id, "quantity": qty}]

    query = {"user_id": user_id}
    if expected_version is not None:
        query["version"] = expected_version
    try:
        changed = await db.carts.update_one(
            query,
            {
                "$set": {
                    "user_id": user_id,
                    "restaurant_id": dish["restaurant_id"],
                    "restaurant_name": rest["name"],
                    "items": items,
                    "updated_at": now,
                },
                "$inc": {"version": 1},
            },
            upsert=existing is None,
        )
    except DuplicateKeyError as exc:
        raise GuardrailViolationError("CART_MODIFIED", "Review the updated cart.") from exc
    if expected_version is not None and not changed.matched_count and not changed.upserted_id:
        raise GuardrailViolationError("CART_MODIFIED", "Review the updated cart.")
    await invalidate_user_confirmations(db, user_id)
    await _clear_stale_pending_confirmations(db, user_id)
    return await build_cart_response(db, user)


async def update_cart_item_quantity(
    db: AsyncDatabase,
    user: Dict[str, Any],
    dish_id: str,
    quantity: int,
) -> Dict[str, Any]:
    """Update quantity of an item in the user's cart and invalidate confirmations."""
    settings = get_settings()
    qty = validate_quantity(quantity, settings.max_item_quantity)
    user_id = user["id"]
    cart = await db.carts.find_one({"user_id": user_id})
    if not cart or not cart.get("items"):
        raise GuardrailViolationError("CART_EMPTY", "Your cart is currently empty.")

    rest = await db.restaurants.find_one({"id": cart["restaurant_id"]})
    validate_restaurant_open(rest)
    await _validate_selection(db, user, cart["restaurant_id"], dish_id)
    items = list(cart["items"])
    found = False
    for it in items:
        if it["dish_id"] == dish_id:
            it["quantity"] = qty
            found = True
            break
    if not found:
        raise GuardrailViolationError("ITEM_NOT_IN_CART", f"Dish '{dish_id}' is not in your cart.")

    await db.carts.update_one(
        {"user_id": user_id},
        {"$set": {"items": items, "updated_at": datetime.now(timezone.utc)}, "$inc": {"version": 1}},
    )
    await invalidate_user_confirmations(db, user_id)
    await _clear_stale_pending_confirmations(db, user_id)
    return await build_cart_response(db, user)


async def remove_cart_item(
    db: AsyncDatabase,
    user: Dict[str, Any],
    dish_id: str,
) -> Dict[str, Any]:
    """Remove a dish from the user's cart and invalidate confirmations."""
    user_id = user["id"]
    cart = await db.carts.find_one({"user_id": user_id})
    if not cart or not cart.get("items"):
        raise GuardrailViolationError("CART_EMPTY", "Your cart is currently empty.")

    remaining = [it for it in cart["items"] if it["dish_id"] != dish_id]
    if len(remaining) == len(cart["items"]):
        raise GuardrailViolationError("ITEM_NOT_IN_CART", f"Dish '{dish_id}' is not in your cart.")

    update_fields: Dict[str, Any] = {
        "items": remaining,
        "updated_at": datetime.now(timezone.utc),
    }
    if not remaining:
        update_fields["restaurant_id"] = None
        update_fields["restaurant_name"] = None
        update_fields["active_budget_limit"] = None

    await db.carts.update_one(
        {"user_id": user_id},
        {"$set": update_fields, "$inc": {"version": 1}},
    )
    await invalidate_user_confirmations(db, user_id)
    await _clear_stale_pending_confirmations(db, user_id)
    if not remaining:
        await db.conversations.update_many(
            {"user_id": user_id, "active_budget_limit": {"$ne": None}},
            {"$set": {"active_budget_limit": None, "updated_at": datetime.now(timezone.utc)}},
        )
    return await build_cart_response(db, user)


async def clear_user_cart(db: AsyncDatabase, user: Dict[str, Any]) -> Dict[str, Any]:
    user_id = user["id"]
    now = datetime.now(timezone.utc)
    await db.carts.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "restaurant_id": None,
                "restaurant_name": None,
                "items": [],
                "active_budget_limit": None,
                "updated_at": now,
            },
            "$inc": {"version": 1},
        },
        upsert=True,
    )
    await invalidate_user_confirmations(db, user_id)
    await _clear_stale_pending_confirmations(db, user_id)
    await db.conversations.update_many(
        {"user_id": user_id, "active_budget_limit": {"$ne": None}},
        {"$set": {"active_budget_limit": None, "updated_at": now}},
    )
    return await build_cart_response(db, user)


async def _revalidate_cart_for_checkout(
    db: AsyncDatabase,
    user: Dict[str, Any],
    budget_override: Optional[float] = None,
    active_request_budget: Optional[float] = None,
) -> Dict[str, Any]:
    """Re-verify restaurant status, dish safety, quantities, and budget before preview or order placement."""
    cart = await build_cart_response(
        db,
        user,
        budget_override=budget_override,
        active_request_budget=active_request_budget,
    )
    if not cart["items"]:
        raise GuardrailViolationError("CART_EMPTY", "Cannot preview or place an order with an empty cart.")

    rest = await db.restaurants.find_one({"id": cart["restaurant_id"]})
    validate_restaurant_open(rest)

    for item in cart["items"]:
        validate_quantity(int(item["quantity"]), get_settings().max_item_quantity)
        dish = await db.dishes.find_one({"id": item["dish_id"]})
        if not dish:
            raise GuardrailViolationError("DISH_NOT_FOUND", f"Dish '{item['dish_id']}' is no longer available.")
        safety = evaluate_dish_safety(
            dish,
            diet=user.get("diet", "veg"),
            user_allergens=user.get("allergens", []),
            restaurant_is_open=True,
        )
        if not safety.allowed:
            raise GuardrailViolationError(
                safety.codes[0] if safety.codes else "SAFETY_BLOCKED",
                " ".join(safety.reasons),
                {"dish_id": item["dish_id"]},
            )

    validate_budget(cart["total"], cart["budget_limit"])
    return cart


async def create_order_preview(
    db: AsyncDatabase,
    user: Dict[str, Any],
    budget_override: Optional[float] = None,
    active_request_budget: Optional[float] = None,
) -> Dict[str, Any]:
    """Run full pre-order validation and issue a cryptographically bound confirmation ID."""
    settings = get_settings()
    cart = await _revalidate_cart_for_checkout(
        db,
        user,
        budget_override=budget_override,
        active_request_budget=active_request_budget,
    )
    active_budget = cart["budget_limit"]

    confirmation = await issue_confirmation(
        db=db,
        user_id=user["id"],
        restaurant_id=cart["restaurant_id"],
        cart_version=cart["version"],
        items=cart["items"],
        subtotal=cart["subtotal"],
        delivery_fee=cart["delivery_fee"],
        taxes=cart["taxes"],
        total=cart["total"],
        budget_limit=active_budget,
    )

    exp = confirmation["expires_at"]
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    needs_hv = bool(confirmation["requires_high_value_confirm"])
    msg = (
        f"Simulated order preview ready (₹{cart['total']:.2f}). Because this exceeds ₹{settings.high_value_threshold_inr:.0f}, a second confirmation is required before placing."
        if needs_hv
        else f"Simulated order preview ready (₹{cart['total']:.2f}). Confirm within {settings.confirmation_ttl_seconds}s to place your order."
    )

    return {
        "confirmation_id": confirmation["confirmation_id"],
        "expires_at": exp.isoformat(),
        "expires_in_seconds": settings.confirmation_ttl_seconds,
        "cart_version": cart["version"],
        "budget_limit": cart["budget_limit"],
        "restaurant_id": cart["restaurant_id"],
        "restaurant_name": cart["restaurant_name"],
        "delivery_address": user.get("address", ""),
        "city": user.get("city", ""),
        "items": cart["items"],
        "subtotal": cart["subtotal"],
        "delivery_fee": cart["delivery_fee"],
        "taxes": cart["taxes"],
        "total": cart["total"],
        "estimated_eta_minutes": cart["estimated_eta_minutes"],
        "distance_km": cart["distance_km"],
        "requires_high_value_confirm": needs_hv,
        "high_value_threshold_inr": settings.high_value_threshold_inr,
        "safety_checks": {
            "diet_verified": user.get("diet", "veg"),
            "allergens_checked": user.get("allergens", []),
            "restaurant_open": True,
            "budget_limit": float(active_budget) if active_budget is not None else None,
            "within_budget": True,
        },
        "is_simulated": True,
        "message": msg,
    }


def serialize_order(order_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Attach computed lifecycle status, timeline steps, and cancellation eligibility."""
    status, timeline, can_cancel = compute_order_lifecycle(order_doc)
    placed_at, remaining = simulation_clock(order_doc)
    ends_at = placed_at + timedelta(seconds=ORDER_STAGE_OFFSETS_SECONDS[OrderStatus.DELIVERED])
    updated_at = order_doc.get("updated_at") or placed_at
    cancelled_at = order_doc.get("cancelled_at")
    return {
        "id": order_doc["id"],
        "user_id": order_doc["user_id"],
        "restaurant_id": order_doc["restaurant_id"],
        "restaurant_name": order_doc["restaurant_name"],
        "city": order_doc.get("city", ""),
        "delivery_address": order_doc.get("delivery_address", ""),
        "items": order_doc.get("items", []),
        "subtotal": float(order_doc["subtotal"]),
        "delivery_fee": float(order_doc["delivery_fee"]),
        "taxes": float(order_doc["taxes"]),
        "total": float(order_doc["total"]),
        "estimated_eta_minutes": int(order_doc.get("estimated_eta_minutes", 25)),
        "distance_km": float(order_doc.get("distance_km", 0.0)),
        "status": status.value,
        "simulation_remaining_seconds": remaining,
        "simulation_ends_at": ends_at.isoformat(),
        "placed_at": placed_at.isoformat() if isinstance(placed_at, datetime) else str(placed_at),
        "updated_at": updated_at.isoformat() if isinstance(updated_at, datetime) else str(updated_at),
        "cancelled_at": cancelled_at.isoformat() if isinstance(cancelled_at, datetime) else cancelled_at,
        "cancellation_reason": order_doc.get("cancellation_reason"),
        "timeline": timeline,
        "can_cancel": can_cancel,
        "is_simulated": True,
        "high_value_verified": bool(order_doc.get("high_value_verified", False)),

        "group_order_id": order_doc.get("group_order_id"),
    }


def _is_transaction_unsupported(exc: OperationFailure) -> bool:
    code = getattr(exc, "code", None)
    msg = str(exc).lower()
    return code in {20, 263} or "transaction numbers are only allowed" in msg or "does not support retryable" in msg


async def place_confirmed_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    confirmation_id: str,
    *,
    high_value_confirmation_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Revalidate cart, atomically consume confirmation ID, insert order, and clear cart.

    Uses a multi-document MongoDB transaction on replica sets/Atlas so confirmation
    consumption, order insertion, and conditional cart clearing (CAS on cart.version)
    commit or roll back together. On standalone dev topologies without transactions,
    falls back to atomic claim -> CAS cart clear -> order insert with explicit compensation.
    """
    from backend.database import get_client

    user_id = user["id"]
    cart = await _revalidate_cart_for_checkout(db, user)
    expected_version = int(cart["version"])

    now = datetime.now(timezone.utc)
    order_id = f"ORD-{secrets.token_hex(4).upper()}"
    base_order_doc: Dict[str, Any] = {
        "id": order_id,
        "user_id": user_id,
        "restaurant_id": cart["restaurant_id"],
        "restaurant_name": cart["restaurant_name"],
        "city": user.get("city", ""),
        "delivery_address": user.get("address", ""),
        "items": cart["items"],
        "subtotal": cart["subtotal"],
        "delivery_fee": cart["delivery_fee"],
        "taxes": cart["taxes"],
        "total": cart["total"],
        "estimated_eta_minutes": cart["estimated_eta_minutes"] or 25,
        "distance_km": cart["distance_km"] or 0.0,
        "status": OrderStatus.PLACED.value,
        "placed_at": now,
        "updated_at": now,
        "cancelled_at": None,
        "cancellation_reason": None,
        "is_simulated": True,
        "high_value_verified": False,
        "confirmation_id": confirmation_id,
    }

    clear_filter = {"user_id": user_id, "version": expected_version}
    clear_update = {
        "$set": {
            "restaurant_id": None,
            "restaurant_name": None,
            "items": [],
            "active_budget_limit": None,
            "updated_at": now,
        },
        "$inc": {"version": 1},
    }

    # Attempt full ACID MongoDB transaction first (MongoDB Atlas / replica sets)
    try:
        client = get_client()
        async with client.start_session() as session:
            async with await session.start_transaction():
                consumed = await verify_and_consume_confirmation(
                    db=db,
                    user_id=user_id,
                    confirmation_id=confirmation_id,
                    current_restaurant_id=cart["restaurant_id"],
                    current_cart_version=expected_version,
                    current_items=cart["items"],
                    current_total=cart["total"],
                    high_value_confirmation_token=high_value_confirmation_token,
                    session=session,
                )
                cleared = await db.carts.find_one_and_update(
                    clear_filter,
                    clear_update,
                    return_document=ReturnDocument.AFTER,
                    session=session,
                )
                if not cleared:
                    raise GuardrailViolationError(
                        "CART_MODIFIED",
                        "Cart was modified concurrently during checkout. Please preview your order again.",
                    )
                base_order_doc["high_value_verified"] = bool(consumed.get("high_value_verified", False))
                await db.orders.insert_one(base_order_doc, session=session)
                await _clear_stale_pending_confirmations(db, user_id, session=session)
                await db.conversations.update_many(
                {"user_id": user_id},
                {"$set": {"last_order_id": base_order_doc["id"], "active_budget_limit": None}},
                session=session,
            )
            return serialize_order(base_order_doc)
    except DuplicateKeyError as exc:
        raise GuardrailViolationError(
            "DUPLICATE_ORDER",
            "An order for this confirmation ID has already been placed.",
        ) from exc
    except OperationFailure as exc:
        if _is_write_conflict(exc):
            raise GuardrailViolationError(
                "CHECKOUT_CONFLICT",
                "A concurrent checkout modified this order or cart. Please retry or preview your order again.",
            ) from exc
        if not _is_transaction_unsupported(exc):
            raise
    except RuntimeError:
        # In-memory test doubles without get_client() initialized fall through to CAS compensation path
        pass

    # Standalone MongoDB fallback: atomic claim -> CAS cart clear -> insert with compensation
    cart_snapshot = await db.carts.find_one({"user_id": user_id, "version": expected_version})
    if not cart_snapshot:
        raise GuardrailViolationError(
            "CART_MODIFIED",
            "Cart was modified concurrently during checkout. Please preview your order again.",
        )

    consumed = await verify_and_consume_confirmation(
        db=db,
        user_id=user_id,
        confirmation_id=confirmation_id,
        current_restaurant_id=cart["restaurant_id"],
        current_cart_version=expected_version,
        current_items=cart["items"],
        current_total=cart["total"],
        high_value_confirmation_token=high_value_confirmation_token,
    )

    cleared = await db.carts.find_one_and_update(
        clear_filter,
        clear_update,
        return_document=ReturnDocument.AFTER,
    )
    if not cleared:
        await release_confirmation_claim(db, confirmation_id, user_id)
        raise GuardrailViolationError(
            "CART_MODIFIED",
            "Cart was modified concurrently during checkout. Please preview your order again.",
        )

    base_order_doc["high_value_verified"] = bool(consumed.get("high_value_verified", False))
    try:
        await db.orders.insert_one(base_order_doc)
    except DuplicateKeyError as exc:
        raise GuardrailViolationError(
            "DUPLICATE_ORDER",
            "An order for this confirmation ID has already been placed.",
        ) from exc
    except OperationFailure as exc:
        if _is_write_conflict(exc):
            await release_confirmation_claim(db, confirmation_id, user_id)
            raise GuardrailViolationError(
                "CHECKOUT_CONFLICT",
                "A concurrent checkout modified this order or cart. Please retry or preview your order again.",
            ) from exc
        raise
    except Exception:
        # Restore cart snapshot and release confirmation claim on unexpected insert failure
        await db.carts.update_one(
            {"user_id": user_id, "version": expected_version + 1},
            {
                "$set": {
                    "restaurant_id": cart_snapshot.get("restaurant_id"),
                    "restaurant_name": cart_snapshot.get("restaurant_name"),
                    "items": cart_snapshot.get("items", []),
                    "active_budget_limit": cart_snapshot.get("active_budget_limit"),
                    "updated_at": datetime.now(timezone.utc),
                },
                "$inc": {"version": 1},
            },
        )
        await release_confirmation_claim(db, confirmation_id, user_id)
        raise

    await _clear_stale_pending_confirmations(db, user_id)
    await db.conversations.update_many({"user_id": user_id}, {"$set": {
        "last_order_id": base_order_doc["id"], "active_budget_limit": None,
    }})
    return serialize_order(base_order_doc)


async def get_order_by_id(
    db: AsyncDatabase,
    user: Dict[str, Any],
    order_id: str,
) -> Dict[str, Any]:
    order_doc = await db.orders.find_one({"id": order_id})
    if not order_doc:
        raise GuardrailViolationError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.")
    validate_user_ownership(order_doc["user_id"], user["id"], "order")
    return serialize_order(order_doc)


async def list_user_orders(
    db: AsyncDatabase,
    user: Dict[str, Any],
    limit: int = 30,
) -> List[Dict[str, Any]]:
    docs = (
        await db.orders.find({"user_id": user["id"]})
        .sort("placed_at", -1)
        .to_list(length=max(1, min(limit, 100)))
    )
    return [serialize_order(d) for d in docs]


async def cancel_user_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    order_id: str,
    reason: Optional[str] = "Cancelled by user",
) -> Dict[str, Any]:
    order_doc = await db.orders.find_one({"id": order_id})
    if not order_doc:
        raise GuardrailViolationError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.")
    validate_user_ownership(order_doc["user_id"], user["id"], "order")

    status, _, can_cancel = compute_order_lifecycle(order_doc)
    if status == OrderStatus.CANCELLED:
        raise GuardrailViolationError("ALREADY_CANCELLED", f"Order '{order_id}' is already cancelled.")
    if not can_cancel:
        raise GuardrailViolationError(
            "CANCEL_WINDOW_CLOSED",
            f"Order '{order_id}' is already {status.value} and can no longer be cancelled.",
        )

    now = datetime.now(timezone.utc)
    updated = await db.orders.find_one_and_update(
        {"id": order_id, "user_id": user["id"]},
        {
            "$set": {
                "status": OrderStatus.CANCELLED.value,
                "cancelled_at": now,
                "updated_at": now,
                "cancellation_reason": (reason or "Cancelled by user")[:200],
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    return serialize_order(updated or order_doc)


# ---------------------------------------------------------------------------
# Group Ordering
# ---------------------------------------------------------------------------

def split_group_bill(participants, delivery, taxes):
    """Apportion each charge separately in paise, largest remainder then join order."""
    weights = [round(p["subtotal"] * 100) for p in participants]
    subtotal = sum(weights)
    for label, charge in (("delivery_share", delivery), ("gst_share", taxes)):
        amount = round(charge * 100)
        pieces = [divmod(amount * w, subtotal or 1) for w in weights]
        spare = amount - sum(q for q, _ in pieces)
        extra = set(sorted(range(len(weights)), key=lambda i: -pieces[i][1])[:spare])
        for i, participant in enumerate(participants):
            participant[label] = (pieces[i][0] + int(i in extra)) / 100
    for p in participants:
        p["payable"] = round(p["subtotal"] + p["delivery_share"] + p["gst_share"], 2)


def _serialize_group_order(doc: Dict[str, Any]) -> Dict[str, Any]:
    settings = get_settings()
    participants_out: List[Dict[str, Any]] = []
    combined_subtotal = 0.0
    for p in doc.get("participants", []):
        p_sub = round(sum(float(it["line_total"]) for it in p.get("items", [])), 2)
        combined_subtotal += p_sub
        participants_out.append(
            {
                "user_id": p["user_id"],
                "name": p["name"],
                "diet": p["diet"],
                "allergens": p.get("allergens", []),
                "items": p.get("items", []),
                "subtotal": p_sub,
                "safety_warnings": p.get("safety_warnings", []),
            }
        )
    delivery_fee = calculate_delivery_fee(doc.get("distance_km", 3.2), combined_subtotal) if combined_subtotal > 0 else 0.0
    taxes = calculate_taxes(combined_subtotal)
    total = round(combined_subtotal + delivery_fee + taxes, 2)
    split_group_bill(participants_out, delivery_fee, taxes)
    created = doc["created_at"]
    updated = doc.get("updated_at") or created
    return {
        "id": doc["id"],
        "share_code": doc["share_code"],
        "title": doc["title"],
        "owner_id": doc["owner_id"],
        "owner_name": doc["owner_name"],
        "restaurant_id": doc["restaurant_id"],
        "restaurant_name": doc["restaurant_name"],
        "city": doc.get("city", ""),
        "status": doc.get("status", "OPEN"),
        "participants": participants_out,
        "combined_subtotal": round(combined_subtotal, 2),
        "delivery_fee": delivery_fee,
        "taxes": taxes,
        "combined_total": total,
        "requires_high_value_confirm": requires_second_confirmation(
            total, settings.high_value_threshold_inr
        ),
        "final_order_id": doc.get("final_order_id"),
        "created_at": created.isoformat() if isinstance(created, datetime) else str(created),
        "updated_at": updated.isoformat() if isinstance(updated, datetime) else str(updated),
        "is_simulated": True,
    }


async def create_group_order(
    db: AsyncDatabase,
    owner: Dict[str, Any],
    title: str,
    restaurant_id: str,
) -> Dict[str, Any]:
    rest = await db.restaurants.find_one({"id": restaurant_id})
    validate_restaurant_open(rest)
    now = datetime.now(timezone.utc)
    doc = {
        "id": f"GRP-{secrets.token_hex(4).upper()}",
        "distance_km": haversine_km(*_user_coords(owner), float(rest["lat"]), float(rest["lng"])),
        "share_code": secrets.token_hex(3).upper(),
        "invite_expires": now + timedelta(days=7),
        "title": title.strip(),
        "owner_id": owner["id"],
        "owner_name": owner["name"],
        "restaurant_id": rest["id"],
        "restaurant_name": rest["name"],
        "city": rest["city"],
        "status": "OPEN",
        "participants": [
            {
                "user_id": owner["id"],
                "name": owner["name"],
                "diet": owner.get("diet", "veg"),
                "allergens": owner.get("allergens", []),
                "items": [],
                "safety_warnings": [],
            }
        ],
        "final_order_id": None,
        "created_at": now,
        "updated_at": now,
    }
    await db.group_orders.insert_one(doc)
    return _serialize_group_order(doc)


async def join_group_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    share_code: str,
) -> Dict[str, Any]:
    doc = await db.group_orders.find_one({"share_code": share_code.strip().upper()})
    if not doc:
        raise GuardrailViolationError("GROUP_NOT_FOUND", "Group order code not found.")
    if doc.get("status") != "OPEN":
        raise GuardrailViolationError("GROUP_CLOSED", "This group order is no longer open.")

    if not any(p["user_id"] == user["id"] for p in doc.get("participants", [])):
        expiry = doc.get("invite_expires")
        if expiry and expiry.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
            raise GuardrailViolationError("INVITE_EXPIRED", "This invitation has expired.")
        participant = {
            "user_id": user["id"],
            "name": user["name"],
            "diet": user.get("diet", "veg"),
            "allergens": user.get("allergens", []),
            "items": [],
            "safety_warnings": [],
        }
        doc = await db.group_orders.find_one_and_update(
            {"id": doc["id"], "status": "OPEN", "participants.user_id": {"$ne": user["id"]}},
            {
                "$unset": {"preview_hash": ""},
                "$push": {"participants": participant},
                "$set": {"updated_at": datetime.now(timezone.utc)},
            },
            return_document=ReturnDocument.AFTER,
        )
    if not doc:
        raise GuardrailViolationError("GROUP_CHANGED", "Group changed. Refresh your groups.")
    return _serialize_group_order(doc)


async def add_item_to_group_order(
    db: AsyncDatabase,
    user: Dict[str, Any],
    group_id: str,
    dish_id: str,
    quantity: int,
    *, absolute: bool = False,
) -> Dict[str, Any]:
    settings = get_settings()
    qty = 0 if absolute and quantity == 0 else validate_quantity(quantity, settings.max_item_quantity)
    doc = await db.group_orders.find_one({"id": group_id})
    if not doc:
        raise GuardrailViolationError("GROUP_NOT_FOUND", "Group order not found.")
    if doc.get("status") != "OPEN":
        raise GuardrailViolationError("GROUP_CLOSED", "This group order has already been finalized.")

    participants = doc.get("participants", [])
    idx = next((i for i, p in enumerate(participants) if p["user_id"] == user["id"]), -1)
    if idx < 0:
        raise GuardrailViolationError("NOT_A_PARTICIPANT", "Join this group order before adding items.")

    previous = [it for it in participants[idx]["items"] if it["dish_id"] == dish_id]
    if absolute and not previous:
        raise GuardrailViolationError("ITEM_NOT_FOUND", "Choose an item from your own plate.")
    if not qty:
        return await _save_group_items(db, doc, idx, [it for it in participants[idx]["items"]
                                                     if it["dish_id"] != dish_id])
    dish = await db.dishes.find_one({"id": dish_id, "restaurant_id": doc["restaurant_id"]})
    if not dish:
        raise GuardrailViolationError("DISH_NOT_FOUND", "Dish not found at this group order's restaurant.")

    rest = await db.restaurants.find_one({"id": doc["restaurant_id"]})
    validate_restaurant_open(rest)

    # Strictly validate item against participant's own diet & allergens
    safety = evaluate_dish_safety(
        dish,
        diet=user.get("diet", "veg"),
        user_allergens=user.get("allergens", []),
        restaurant_is_open=True,
    )
    if not safety.allowed:
        raise GuardrailViolationError("SAFETY_BLOCKED", " ".join(safety.reasons))

    if previous and not absolute:
        qty = validate_quantity(previous[0]["quantity"] + qty, settings.max_item_quantity)
    items = [it for it in participants[idx]["items"] if it["dish_id"] != dish_id]
    items.append(dict(dish_id=dish_id, dish_name=dish["name"], unit_price=dish["price"],
                      quantity=qty, line_total=round(dish["price"] * qty, 2),
                      **{k: dish[k] for k in ("veg_type", "jain_friendly", "allergens", "prep_minutes", "spice_level")}))
    return await _save_group_items(db, doc, idx, items)


async def _save_group_items(db, doc, idx, items):
    from copy import deepcopy
    participants = deepcopy(doc["participants"])
    participants[idx]["items"] = items
    for member in participants:
        member["safety_warnings"] = sorted({
            f"{it['dish_name']} contains {a}, a listed allergy in this group."
            for it in member["items"] for other in participants if other != member
            for a in set(it["allergens"]).intersection(other.get("allergens", []))
        })
    updated = await db.group_orders.find_one_and_update(
        {"id": doc["id"], "status": "OPEN", "participants": doc["participants"]},
        {
            "$set": {
                "participants": participants,
                "preview_hash": None,
                "high_value_confirmed": False,
                "high_value_token_hash": None,
                "high_value_confirmed_at": None,
                "high_value_confirmed_total": None,
                "updated_at": datetime.now(timezone.utc),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise GuardrailViolationError("GROUP_CHANGED", "Group changed. Refresh before editing.")
    return _serialize_group_order(updated)


def _compute_group_totals(doc: Dict[str, Any], owner: Dict[str, Any], rest: Dict[str, Any]) -> tuple[List[Dict[str, Any]], float, float, float, float, float]:
    combined_items: List[Dict[str, Any]] = []
    subtotal = 0.0
    for p in doc.get("participants", []):
        for it in p.get("items", []):
            subtotal += float(it["line_total"])
            combined_items.append(
                {
                    "dish_id": it["dish_id"],
                    "restaurant_id": doc["restaurant_id"],
                    "restaurant_name": doc["restaurant_name"],
                    "dish_name": f"{it['dish_name']} ({p['name']})",
                    "veg_type": it["veg_type"],
                    "jain_friendly": it["jain_friendly"],
                    "spice_level": it["spice_level"],
                    "allergens": it.get("allergens", []),
                    "unit_price": it["unit_price"],
                    "quantity": it["quantity"],
                    "line_total": it["line_total"],
                    "prep_minutes": it["prep_minutes"],
                }
            )
    user_lat, user_lng = _user_coords(owner)
    dist_km = haversine_km(user_lat, user_lng, float(rest["lat"]), float(rest["lng"]))
    delivery_fee = calculate_delivery_fee(dist_km, subtotal)
    taxes = calculate_taxes(subtotal)
    total = round(subtotal + delivery_fee + taxes, 2)
    return combined_items, round(subtotal, 2), delivery_fee, taxes, total, dist_km


async def _validate_selection(db, user, restaurant_id, dish_id):
    dish = await db.dishes.find_one({"id": dish_id, "restaurant_id": restaurant_id})
    if not dish:
        raise GuardrailViolationError("DISH_NOT_FOUND", "This dish is no longer available.")
    safety = evaluate_dish_safety(dish, diet=user["diet"], user_allergens=user.get("allergens", []),
                                  restaurant_is_open=True)
    if not safety.allowed:
        raise GuardrailViolationError("SAFETY_BLOCKED", " ".join(safety.reasons))
    return dish


async def _group_quote(db, doc, owner, rest):
    # Resolve old carts and recheck the current menu before pricing.
    ids = [it["dish_id"] for p in doc["participants"] for it in p["items"]]
    menu = {d["id"]: d for d in await db.dishes.find(
        {"restaurant_id": rest["id"], "id": {"$in": ids}}).to_list(length=None)}
    from copy import deepcopy
    current = deepcopy(doc)
    for member in current["participants"]:
        for it in member["items"]:
            dish = menu.get(it["dish_id"])
            if not dish:
                raise GuardrailViolationError("DISH_NOT_FOUND", "Remove unavailable items before checkout.")
            for k in ("prep_minutes", "spice_level", "allergens", "veg_type", "jain_friendly"):
                it[k] = dish[k]
            it["dish_name"] = dish["name"]
    return _compute_group_totals(current, owner, rest)


async def _check_group(db, doc, owner, total):
    cart = await db.carts.find_one({"user_id": owner["id"]}) or {}
    validate_budget(total, _resolve_effective_budget(owner.get("default_budget"), None,
                                                    cart.get("active_budget_limit")))
    for participant in doc["participants"]:
        if not participant["items"]:
            continue
        user = await db.users.find_one({"id": participant["user_id"]})
        if not user:
            raise GuardrailViolationError("PROFILE_MISSING", "A participant profile is unavailable.")
        for item in participant["items"]:
            dish = await _validate_selection(db, user, doc["restaurant_id"], item["dish_id"])
            qty = validate_quantity(item["quantity"], get_settings().max_item_quantity)
            if dish["price"] != item["unit_price"] or round(dish["price"] * qty, 2) != item["line_total"]:
                raise GuardrailViolationError("PRICE_CHANGED", "Menu price changed. Rebuild this group cart.")


async def preview_group(db, owner, group_id):
    doc = await db.group_orders.find_one({"id": group_id, "owner_id": owner["id"], "status": "OPEN"})
    if not doc:
        raise GuardrailViolationError("OWNER_ONLY_ACTION", "Only the owner can preview an open group.")
    rest = await db.restaurants.find_one({"id": doc["restaurant_id"]})
    validate_restaurant_open(rest)
    items, subtotal, fee, tax, total, distance = await _group_quote(db, doc, owner, rest)
    if not items:
        raise GuardrailViolationError("CART_EMPTY", "Add an item before previewing.")
    await _check_group(db, doc, owner, total)
    key = secrets.token_urlsafe(32)
    expiry = datetime.now(timezone.utc) + timedelta(seconds=get_settings().confirmation_ttl_seconds)
    result = await db.group_orders.update_one(
        {"id": group_id, "status": "OPEN", "participants": doc["participants"]},
        {"$set": {"preview_hash": hashlib.sha256(key.encode()).hexdigest(), "preview_total": total,
                  "preview_expires": expiry, "high_value_confirmed": False, "distance_km": distance,
                  "preview_address": owner.get("address", ""), "preview_items": items}})
    if not result.matched_count:
        raise GuardrailViolationError("CART_MODIFIED", "Group changed. Preview again.")
    return {"confirmation_id": key, "total": total, "items": items,
            "subtotal": subtotal, "delivery_fee": fee, "taxes": tax, "expires_at": expiry,
            "delivery_address": owner.get("address", ""), "restaurant_name": rest["name"],
            "estimated_eta_minutes": calculate_eta_minutes(max(it["prep_minutes"] for it in items), distance,
                get_settings().delivery_speed_kmh, get_settings().delivery_pickup_buffer_minutes),
            "requires_high_value_confirm": requires_second_confirmation(total, get_settings().high_value_threshold_inr)}


async def grant_group_high_value_confirmation(
    db: AsyncDatabase,
    owner: Dict[str, Any],
    group_id: str,
    acknowledge_amount_inr: float,
) -> Dict[str, Any]:
    """Record mandatory second-stage owner approval for group orders strictly above ₹2,000."""
    doc = await db.group_orders.find_one({"id": group_id})
    if not doc:
        raise GuardrailViolationError("GROUP_NOT_FOUND", "Group order not found.")
    if doc["owner_id"] != owner["id"]:
        raise GuardrailViolationError(
            "OWNER_ONLY_ACTION",
            "Only the group order creator can confirm a high-value group order.",
        )
    if doc.get("status") != "OPEN":
        raise GuardrailViolationError("GROUP_CLOSED", "This group order is already finalized.")

    rest = await db.restaurants.find_one({"id": doc["restaurant_id"]})
    validate_restaurant_open(rest)
    combined_items, _, _, _, total, _ = await _group_quote(db, doc, owner, rest)
    if not combined_items:
        raise GuardrailViolationError("CART_EMPTY", "Add at least one item before confirming the group order.")

    settings = get_settings()
    if not requires_second_confirmation(total, settings.high_value_threshold_inr):
        raise GuardrailViolationError(
            "HIGH_VALUE_NOT_REQUIRED",
            "This group order does not exceed the ₹2,000 high-value threshold.",
        )
    if round(float(acknowledge_amount_inr), 2) != total:
        raise GuardrailViolationError(
            "AMOUNT_MISMATCH",
            f"Acknowledged amount ₹{acknowledge_amount_inr:.2f} does not match group total ₹{total:.2f}.",
        )

    hv_token = f"ghvc_{secrets.token_urlsafe(24)}"
    hv_token_hash = hashlib.sha256(hv_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)
    updated = await db.group_orders.find_one_and_update(
        {"id": group_id, "owner_id": owner["id"], "status": "OPEN",
         "preview_hash": doc.get("preview_hash"), "preview_total": total,
         "preview_expires": {"$gt": now}},
        {
            "$set": {
                "high_value_confirmed": True,
                "high_value_token_hash": hv_token_hash,
                "high_value_confirmed_at": now,
                "high_value_confirmed_total": total,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise GuardrailViolationError("GROUP_CLOSED", "Unable to record high-value confirmation.")
    return {
        "group_id": group_id,
        "high_value_confirmed": True,
        "high_value_confirmation_token": hv_token,
        "confirmed_total": total,
    }


async def finalize_group_order(
    db: AsyncDatabase,
    owner: Dict[str, Any],
    group_id: str,
    *,
    confirmation_id: str,
    high_value_confirmation_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Only the group creator can atomically finalize the shared cart into a simulated order."""
    doc = await db.group_orders.find_one({"id": group_id})
    if not doc:
        raise GuardrailViolationError("GROUP_NOT_FOUND", "Group order not found.")
    if doc["owner_id"] != owner["id"]:
        raise GuardrailViolationError(
            "OWNER_ONLY_ACTION",
            "Only the group order creator can finalize and place the order.",
        )
    if doc.get("status") != "OPEN":
        raise GuardrailViolationError("GROUP_CLOSED", "This group order is already finalized.")

    rest = await db.restaurants.find_one({"id": doc["restaurant_id"]})
    validate_restaurant_open(rest)

    combined_items, subtotal, delivery_fee, taxes, total, dist_km = await _group_quote(db, doc, owner, rest)
    max_prep = max((it["prep_minutes"] for it in combined_items), default=0)
    if not combined_items:
        raise GuardrailViolationError("CART_EMPTY", "Add at least one item before finalizing the group order.")

    settings = get_settings()
    needs_hv = requires_second_confirmation(total, settings.high_value_threshold_inr)
    await _check_group(db, doc, owner, total)
    digest = hashlib.sha256(confirmation_id.encode()).hexdigest()
    if (doc.get("preview_hash") != digest or doc.get("preview_total") != total
            or doc.get("preview_items") != combined_items or doc.get("preview_address") != owner.get("address", "")
            or doc.get("distance_km") != dist_km):
        raise GuardrailViolationError("CONFIRMATION_INVALIDATED", "Preview this group again.")
    claim_query: Dict[str, Any] = {
        "participants": doc["participants"],
        "preview_hash": digest,
        "preview_expires": {"$gt": datetime.now(timezone.utc)},
        "id": group_id,
        "owner_id": owner["id"],
        "status": "OPEN",
    }
    if needs_hv:
        stored_hash = doc.get("high_value_token_hash")
        confirmed_total = doc.get("high_value_confirmed_total")
        if not doc.get("high_value_confirmed") or not stored_hash or not doc.get("high_value_confirmed_at"):
            raise GuardrailViolationError(
                "HIGH_VALUE_CONFIRMATION_REQUIRED",
                f"Combined group total ₹{total:.2f} exceeds ₹2,000. Complete second-stage confirmation first.",
                {"total": total, "threshold": settings.high_value_threshold_inr},
            )
        if confirmed_total is None or round(float(confirmed_total), 2) != total:
            raise GuardrailViolationError(
                "HIGH_VALUE_CONFIRMATION_INVALIDATED",
                "Group order total changed after high-value confirmation. Please confirm again.",
                {"total": total},
            )
        if not high_value_confirmation_token or not isinstance(high_value_confirmation_token, str):
            raise GuardrailViolationError(
                "HIGH_VALUE_TOKEN_REQUIRED",
                "A valid high_value_confirmation_token is required to finalize this group order.",
                {"total": total},
            )
        provided_hash = hashlib.sha256(high_value_confirmation_token.strip().encode("utf-8")).hexdigest()
        if not secrets.compare_digest(provided_hash, str(stored_hash)):
            raise GuardrailViolationError(
                "HIGH_VALUE_TOKEN_INVALID",
                "Invalid high_value_confirmation_token. Group order finalization rejected.",
            )
        claim_query["high_value_confirmed"] = True
        claim_query["high_value_token_hash"] = stored_hash

    now = datetime.now(timezone.utc)
    order_id = f"ORD-{secrets.token_hex(4).upper()}"
    order_doc = {
        "id": order_id,
        "user_id": owner["id"],
        "restaurant_id": doc["restaurant_id"],
        "restaurant_name": doc["restaurant_name"],
        "city": doc["city"],
        "delivery_address": owner.get("address", ""),
        "items": combined_items,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "taxes": taxes,
        "total": total,
        "estimated_eta_minutes": calculate_eta_minutes(
            max_prep, dist_km, settings.delivery_speed_kmh, settings.delivery_pickup_buffer_minutes
        ),
        "distance_km": dist_km,
        "status": OrderStatus.PLACED.value,
        "placed_at": now,
        "updated_at": now,
        "is_simulated": True,
        "high_value_verified": bool(needs_hv),
        "group_order_id": group_id,
    }
    try:
        async with db.client.start_session() as session:
            async with await session.start_transaction():
                claimed_group = await db.group_orders.find_one_and_update(
                    claim_query, {"$set": {"status": "FINALIZED", "final_order_id": order_id, "updated_at": now}},
                    return_document=ReturnDocument.AFTER, session=session)
                if not claimed_group:
                    raise GuardrailViolationError("GROUP_FINALIZE_CONFLICT", "Group changed. Request a new preview.")
                await db.orders.insert_one(order_doc, session=session)
    except OperationFailure as exc:
        raise GuardrailViolationError("GROUP_FINALIZE_CONFLICT",
                                      "Could not confirm checkout. Check order history before retrying.") from exc

    return {
        "group": _serialize_group_order(claimed_group),
        "order": serialize_order(order_doc),
    }


async def list_user_group_orders(db: AsyncDatabase, user_id: str) -> List[Dict[str, Any]]:
    docs = (
        await db.group_orders.find({"participants.user_id": user_id})
        .sort("updated_at", -1)
        .to_list(length=30)
    )
    return [_serialize_group_order(d) for d in docs]


async def get_group_order_by_id(
    db: AsyncDatabase,
    group_id: str,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    doc = await db.group_orders.find_one({"id": group_id})
    if not doc:
        raise GuardrailViolationError("GROUP_NOT_FOUND", "Group order not found.")
    if user_id is not None:
        is_owner = doc.get("owner_id") == user_id
        is_participant = any(p.get("user_id") == user_id for p in doc.get("participants", []))
        if not (is_owner or is_participant):
            raise GuardrailViolationError(
                "FORBIDDEN_CROSS_USER_ACCESS",
                "You do not have permission to view this group order.",
            )
    return _serialize_group_order(doc)
