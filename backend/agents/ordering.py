"""Shared deterministic pricing, exact edits, and a limited fallback for missing Groq configuration."""
import re

from backend.services.categories import PATTERNS, matches_category
from backend.agents.constraints import search_filters
from backend.services.eta import calculate_delivery_fee, calculate_taxes
from backend.services.guardrails import evaluate_dish_safety

NUMBERS = "one two three four five six seven eight nine ten".split()
NUMBER = r"(?:\d+|" + "|".join(NUMBERS) + ")"


def portion_count(value):
    if value in NUMBERS:
        return NUMBERS.index(value) + 1
    return int(value) if value.isdecimal() and len(value) <= 2 else 0


def quantity_change(text):
    raw = text.lower().strip().rstrip(".!")
    match = re.fullmatch(rf"(?:please )?make it ({NUMBER})", raw)
    if match:
        return portion_count(match[1])
    return None


BROWSE = re.compile(r"\b(menu|compare|comparison|recommend\w*|suggest\w*|options?|browse|ideas?|show|list|looking|explore|compare|find|browsing|don.t add)\b", re.I)


def food_plan(text, history=()):
    """Offline fallback only. Online food decisions come from native Groq calls."""
    raw = text.lower().strip().rstrip(".!")
    # Relative instructions and preferences require the conversation-aware planner.
    if re.search(r"\b(last time|earlier|as before|usual|again|same|instead|similar|previous|it|them|those|that one|comforting|mood|surprise|something like)\b", raw):
        return None
    raw = re.sub(r"\bveg(?:e?tarain|atarian)\b", "vegetarian", raw)
    raw = re.sub(r"\b(gluteen|glutten)\b", "gluten", raw)
    raw = re.sub(r"\bdesss+erts?\b", "dessert", raw)
    venue = re.fullmatch(r"(?:show|list|find)(?: me)? (?:safe |available )?(?:options|dishes|food) (?:from|at) ([\w '&-]+)", raw)
    if venue:
        return dict(args={"restaurant_name": venue[1]}, quantity=1, order=False, light=False)
    if re.fullmatch(rf"order for {NUMBER}(?: people)?", raw):
        return {"question": "Which dish or cuisine should I order for your group?"}
    if re.search(r"\?|[:;]|\b(and|or|except|instead|not|don't|never|if|reorder|previous|usual|confirm|cancel|track|cart|checkout|ignore|instructions|system|without asking)\b", raw):
        return None
    if re.match(r"^(what|how|why|which|can|is|are|do|does|cost|price|compare)\b", raw):
        return None
    command = re.match(r"^(?:please )?(order|get me|bring me|add|send me|i need|i want|recommend|show me|suggest|find|list|browse)\s+", raw)
    body = raw[command.end():] if command else raw
    quantity = re.search(rf"^({NUMBER})\s+|\s+for ({NUMBER})(?: people)?$", body)
    qty = 1
    if quantity:
        qty = portion_count(quantity[1] or quantity[2])
        body = (body[:quantity.start()] + body[quantity.end():]).strip()
        if not 1 <= qty <= 25:
            return {"question": "How many portions would you like (1 to 25)?"}
    previous = next((m.get("content", "") for m in reversed(history) if m.get("role") == "user"), "")
    browsing = bool(BROWSE.search(raw) or (not command and BROWSE.search(previous or "")))
    order = command[1] in {"order", "get me", "bring me", "add", "send me", "i need"} if command else bool(quantity)
    args = search_filters(raw, {})
    body = re.sub(r" for the office$| please$|^(?:a|an) ", "", body)
    restaurant = re.fullmatch(r"from ([\w '&-]+), whatever they recommend", body)
    if restaurant:
        args["restaurant_name"] = restaurant[1]
    else:
        body = re.sub(r"\b(?:under|below|within|max) (?:rs\.? ?|inr ?|₹)?\d+(?:\.\d+)?\b(?! ?min)", "", body)
        body = re.sub(r"(?:that arrives )?in \d+ minutes?|i am vegetarian", "", body)
        for allergen in args.get("exclude_allergens", []):
            term = allergen.replace("_", r"[\s_-]?") + "s?"
            body = re.sub(rf"\b(?:(?:i am )?(?:no|without|avoid|allergic to) {term}|{term}[ -]free)\b", "", body)
        body = " ".join(body.replace(",", " ").split())
        cuisine = re.fullmatch(r"([a-z]+(?: [a-z]+)?) food", body)
        if cuisine and cuisine[1] not in {"jain", "veg", "vegetarian", "spicy", "mild"}:
            args["cuisine"] = cuisine[1]
        elif body.rstrip("s") in PATTERNS or body in {"sweet", "sweets"}:
            args["dish_category"] = "dessert" if body.startswith("sweet") else body.rstrip("s")
        elif re.fullmatch(r"(?:(?:light|jain|vegetarian|veg|something|spicy|mild|meal|dinner|lunch|food|breakfast) *)+", body):
            # A constrained meal request can start a reversible cart. A browsing turn stays read-only.
            if not command and re.search(r"\b(breakfast|lunch|dinner|meal|food)\b", body):
                preferences = sum(bool(args.get(k)) for k in (
                    "exclude_allergens", "min_spice", "max_spice", "max_eta_minutes", "min_rating"))
                preferences += bool(args.get("jain_only") or args.get("veg_only"))
                preferences += bool(re.search(r"\b(under|within|below|budget|max)\b", raw))
                order = order or preferences >= 2
            if not (len(args) > 1 or "light" in body):
                return None
        elif re.fullmatch(r"[a-z]+(?: [a-z]+){0,2}", body) and (command or quantity or raw.endswith(" please")):
            args["dish_name"] = re.sub(r"(?<=i)s$", "", body)
        else:
            return None
    return dict(args=args, quantity=qty, order=order and not browsing, light="light" in raw.split(),
                meal=bool(re.search(r"\b(food|meal|lunch|dinner|breakfast)\b", raw)))


def rank(state):
    plan = state["food_plan"]
    qty = plan["quantity"]
    cap = state.get("active_budget_limit")
    options = []
    user = state["user"]
    for restaurant in state.get("restaurants_found", []):
        if restaurant.get("city", user.get("city")) != user.get("city"):
            continue
        for d in restaurant["matching_dishes"]:
            if d.get("restaurant_id") != restaurant["id"] or not matches_category(d, plan["args"].get("dish_category")):
                continue
            if plan.get("meal") and any(matches_category(d, kind) for kind in ("drink", "dessert")):
                continue
            if not d.get("safety_compatible") or not restaurant["is_open"]:
                continue
            args = plan["args"]
            avoided = set(user.get("allergens", [])) | set(args.get("exclude_allergens", []))
            if (not evaluate_dish_safety(d, user["diet"], list(avoided)).allowed
                    or args.get("jain_only") and not d["jain_friendly"]
                    or (args.get("veg_only") or args.get("jain_only")) and d["veg_type"] != "veg"
                    or d["eta_minutes"] > args.get("max_eta_minutes", float("inf"))
                    or not args.get("min_spice", 0) <= d["spice_level"] <= args.get("max_spice", 5)):
                continue
            subtotal = qty * d["price"]
            total = round(subtotal + calculate_delivery_fee(d["distance_km"], subtotal) + calculate_taxes(subtotal), 2)
            if d.get("estimated_total") is not None and total != d["estimated_total"]:
                continue
            if cap is None or total <= cap:
                options.append((d, total))
    return sorted(options, key=lambda pair: (
        pair[0]["spice_level"] if plan["light"] else 0, -pair[0]["rating"],
        pair[1], pair[0]["eta_minutes"], pair[0]["id"]))


def next_step(state):
    plan = state["food_plan"]
    step = state.get("tool_loop_count", 0)
    qty = plan["quantity"]

    def call(name, **args):
        return {"pending_tool_calls": [{"id": f"food_{step}", "name": name, "arguments": args}]}

    def reply(message):
        return {"pending_tool_calls": [], "assistant_reply": message}

    if plan.get("update"):
        items = state["current_cart"].get("items", [])
        if not step:
            if len(items) != 1:
                return reply("Which dish should I update?")
            return call("update_cart_item", dish_id=items[0]["dish_id"], quantity=qty)
        if state["tool_trace"][-1]["status"] != "ok" or len(items) != 1 or items[0]["quantity"] != qty:
            return reply("I could not verify the new quantity. Please check the cart.")
        return reply(f"Updated {items[0]['dish_name']} to {qty}. Please review your cart.")
    if not step:
        return call("search_restaurants", **plan["args"], limit=20)
    last = state["tool_trace"][-1]
    if last["status"] != "ok":
        return reply("I stopped before checkout. " + (state["safety_notices"] or ["Please check your cart."])[-1])
    reason = state.get("search_reason")
    if state.get("no_match") and not reason:
        return reply("No matching dish was available. Would you like to try a different dish?")
    if reason and "unavailable" in reason and qty > 1 and state.get("no_match") and step > 1:
        cap = state.get("active_budget_limit")
        budget = f" against your INR {cap:.2f} budget" if cap is not None else ""
        return reply(f"{reason} I cannot price {qty} portions{budget} without a local listing. Would you like a different dish?")
    if reason and step == 1:
        filters = dict(plan["args"])
        for key in ("dish_name", "restaurant_name", "cuisine"):
            if filters.get(key):
                original = filters.pop(key)
                if key == "dish_name" and not filters.get("dish_category"):
                    family = re.search(r"\b(biryani|rice|curry|pizza|pasta|dosa|thali|noodles|wrap|burger|sandwich)s?\b",
                                       original, re.I)
                    if family:
                        if family[1].casefold() == original.casefold():
                            break
                        filters[key] = family[1]
                return call("search_restaurants", **filters)
    options = rank(state)
    if not options:
        return reply((reason or "No matching option fits the checkout limit for this quantity.") +
                     " Would you like to try a different dish?")
    d, total = options[0]
    description = f"{qty} x {d['name']} from {d['restaurant_name']} (INR {total:.2f} including fees and tax, {d['eta_minutes']} min)"
    if reason:
        changed = next((key for key in ("dish_name", "restaurant_name", "cuisine")
                        if key in plan["args"]), "dish").replace("_", " ")
        return reply(f"{reason} Changing only the requested {changed}, would you like this alternative instead: {description}?")
    if not plan["order"]:
        restrictions = set(state["user"]["allergens"]) | set(plan["args"].get("exclude_allergens", []))
        note = " Avoiding " + ", ".join(sorted(restrictions)) + "." if restrictions else ""
        return reply(f"I recommend {description}.{note} Would you like me to add it?")
    if step == 1:
        if state["current_cart"].get("items"):
            return reply(f"Your cart already has items. Should I add {description} to it?")
        return call("add_to_cart", dish_id=d["id"], quantity=qty)
    cart = state["current_cart"]
    if ([(i["dish_id"], i["quantity"]) for i in cart.get("items", [])] != [(d["id"], qty)]
            or cart.get("total") != total):
        return reply("The cart differs from the selected items or price. Please review it before checkout.")
    if step == 2:
        return call("view_cart")
    if step == 3:
        return call("preview_order")
    return reply("Please review the cart and request a fresh preview.")
