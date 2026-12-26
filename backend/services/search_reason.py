"""Explain an empty search using actual candidates, without returning rejected dishes."""
from backend.services.categories import matches_category
from backend.services.allergens import normalize
from backend.config import get_settings
from backend.services.commerce import _user_coords, _resolve_effective_budget
from backend.services.eta import calculate_delivery_fee, calculate_eta_minutes, calculate_taxes, haversine_km
from backend.services.guardrails import evaluate_dish_safety


async def explain_empty(db, user, filters):
    city = filters["city"]
    rests = await db.restaurants.find({"city": city}).to_list(length=200)
    for key, field in (("restaurant_name", "name"), ("cuisine", "cuisine")):
        value = filters.get(key)
        if value:
            rests = [r for r in rests if value.casefold() in r[field].casefold()]
            if not rests:
                return f"The requested {field if field == 'cuisine' else 'restaurant'} is unavailable in {city}."
    by_id = {r["id"]: r for r in rests}
    rows = await db.dishes.find({"restaurant_id": {"$in": list(by_id)}}).to_list(length=None)
    target = (filters.get("dish_name") or "").casefold()
    rows = [d for d in rows if target in d["name"].casefold() and matches_category(d, filters.get("dish_category"))]
    if not rows:
        label = filters.get("dish_category") or "dish"
        return f"The requested {label} is unavailable in {city}."
    rows = [d for d in rows if by_id[d["restaurant_id"]]["is_open"]]
    if not rows:
        return "All matching restaurants are closed."
    diet = user["diet"]
    if filters.get("jain_only"):
        diet = "jain"
    elif filters.get("veg_only") and diet != "jain":
        diet = "veg"
    rows = [d for d in rows if evaluate_dish_safety(d, diet, []).allowed]
    if not rows:
        return f"I cannot suggest that with the {diet} diet restriction."
    avoided = normalize(user.get("allergens")) | normalize(filters.get("exclude_allergens"))
    compatible = [d for d in rows if evaluate_dish_safety(d, diet, list(avoided)).allowed]
    if not compatible:
        conflicts = avoided.intersection(normalize(a for d in rows for a in d["allergens"]))
        return "I cannot suggest the matching dishes due to allergen conflicts: " + ", ".join(sorted(conflicts)) + "."
    settings = get_settings()
    cap = (await db.carts.find_one({"user_id": user["id"]}) or {}).get("active_budget_limit")
    budget = _resolve_effective_budget(user.get("default_budget"), None, cap)
    if filters.get("max_total") is not None:
        budget = min(budget, filters["max_total"]) if budget is not None else filters["max_total"]
    reasons = set()
    for d in compatible:
        r = by_id[d["restaurant_id"]]
        distance = haversine_km(*_user_coords(user), r["lat"], r["lng"])
        eta = calculate_eta_minutes(d["prep_minutes"], distance, settings.delivery_speed_kmh,
                                    settings.delivery_pickup_buffer_minutes)
        price = d["price"]
        subtotal = round(price * filters.get("portions", 1), 2)
        if budget is not None and round(subtotal + calculate_delivery_fee(distance, subtotal) + calculate_taxes(subtotal), 2) > budget:
            reasons.add("checkout budget including tax and delivery")
        if filters.get("max_eta_minutes") and eta > filters["max_eta_minutes"]:
            reasons.add("delivery time")
        if not (filters.get("min_spice") or 0) <= d["spice_level"] <= (filters.get("max_spice") or 5):
            reasons.add("spice level")
        if (r["rating"] < (filters.get("min_rating") or 0) or price < (filters.get("min_price") or 0)
                or price > (filters.get("max_price") if filters.get("max_price") is not None else float("inf"))):
            reasons.add("price or rating")
    return "No matching option satisfies the " + " and ".join(sorted(reasons) or ["combined filters"]) + "."
