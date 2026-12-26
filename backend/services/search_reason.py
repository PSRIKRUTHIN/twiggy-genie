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
        return f"The requested {label} is unavailable in {city}. I cannot quote it from the local menus."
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
    checks = [
        ("restaurant rating", lambda d: by_id[d["restaurant_id"]]["rating"] >= (filters.get("min_rating") or 0)),
        ("item price", lambda d: (filters.get("min_price") or 0) <= d["price"]
         <= (filters["max_price"] if filters.get("max_price") is not None else float("inf"))),
        ("spice level", lambda d: (filters.get("min_spice") or 0) <= d["spice_level"]
         <= (filters["max_spice"] if filters.get("max_spice") is not None else 5)),
    ]
    for label, matches in checks:
        compatible = [d for d in compatible if matches(d)]
        if not compatible:
            return f"No otherwise compatible dish in {city} meets the requested {label}."
    totals = []
    for d in compatible:
        r = by_id[d["restaurant_id"]]
        distance = haversine_km(*_user_coords(user), r["lat"], r["lng"])
        eta = calculate_eta_minutes(d["prep_minutes"], distance, settings.delivery_speed_kmh,
                                    settings.delivery_pickup_buffer_minutes)
        price = d["price"]
        subtotal = round(price * filters.get("portions", 1), 2)
        total = round(subtotal + calculate_delivery_fee(distance, subtotal) + calculate_taxes(subtotal), 2)
        if not filters.get("max_eta_minutes") or eta <= filters["max_eta_minutes"]:
            totals.append(total)
    if not totals:
        return f"No compatible dish can arrive within {filters['max_eta_minutes']} minutes."
    if budget is not None and totals and min(totals) > budget:
        return (f"No matching {filters.get('dish_category') or 'dish'} fits your budget in {city}. "
                f"The lowest compatible total for {filters.get('portions', 1)} portion(s) "
                f"is ₹{min(totals):,.2f} with delivery and GST. It exceeds your ₹{budget:,.2f} budget "
                f"by ₹{min(totals)-budget:,.2f}.")
    return "I could not verify an available match for all the requested filters."
