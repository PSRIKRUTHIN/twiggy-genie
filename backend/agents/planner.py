"""Translate one untrusted Groq function call into a validated LangGraph action."""
import json
import re

from pydantic import ValidationError

from backend.agents.constraints import search_filters
from backend.agents.provider import arguments
from backend.agents.catalogue import constrained_meal, requested_name
from backend.agents.ordering import BROWSE, NUMBER, portion_count, rank
from backend.schemas import mcp_tools as schemas
from backend.services.categories import PATTERNS
from backend.services.allergens import mentions, normalize

INPUTS = {
    "search_restaurants": schemas.SearchRestaurantsInput,
    "get_menu": schemas.GetMenuInput,
    "add_to_cart": schemas.AddToCartInput,
    "update_cart_item": schemas.UpdateCartItemInput,
    "remove_from_cart": schemas.RemoveFromCartInput,
    "view_cart": schemas.ViewCartInput,
    "preview_order": schemas.PreviewOrderInput,
    "get_order_history": schemas.GetOrderHistoryInput,
    "track_order": schemas.TrackOrderInput,
}


def stop(message):
    return {"pending_tool_calls": [], "assistant_reply": message}


def action(name, args, key):
    return {"pending_tool_calls": [{"name": name, "arguments": args, "id": key}]}


def options(state):
    plan = state.get("selection")
    if not plan:
        return []
    return rank({**state, "food_plan": plan})


def conflict_reason(state):
    included, excluded = mentions(state.get("user_message", ""))
    conflicts = included & (normalize((state.get("user") or {}).get("allergens")) | excluded)
    if conflicts:
        return ("I cannot add the requested dish because of an allergy conflict with "
                + ", ".join(sorted(conflicts)).replace("_", " ") + ". The requested combination is unavailable.")


def resolve(value, rows):
    if not isinstance(value, str):
        return None
    key = " ".join(value.casefold().split())
    matches = {r["id"] for r in rows if key and key in (
        r["id"].casefold(), " ".join(r["name"].casefold().split()))}
    return next(iter(matches)) if len(matches) == 1 else None


def validated_pick(state):
    """Complete only a verified, delegated selection after a bounded correction."""
    plan = state.get("selection") or {}
    choices = options(state)
    if (plan.get("order") and plan.get("purpose") in {"meal", "dish"} and choices
            and not plan.get("server_lookup") and not state.get("search_reason")
            and (plan.get("replace_id") or not state.get("current_cart", {}).get("items"))
            and state.get("tool_loop_count", 0) + 3 <= state.get("max_tool_loops", 6)
            and all(t["status"] == "ok" and t["tool_name"] in {"search_restaurants", "get_menu"}
                    for t in state.get("tool_trace", []))):
        return validate_call(state, dict(name="add_to_cart", id="verified_pick", arguments=json.dumps(
            dict(dish_id=choices[0][0]["id"], quantity=plan["quantity"]))))
    return stop(grounded_reply(state, ""))


def weather_only(text):
    """Identify weather requests that do not require food recommendations."""

    text = (text or "").lower()

    weather_requested = re.search(
        r"\b(weather|temperature|mausam|baarish|barish|"
        r"rain|rainy|garmi|sardi|forecast)\b|मौसम|बारिश",
        text,
        re.I,
    )

    if not weather_requested:
        return False

    no_food = re.search(
        r"\b(?:do not|don't|dont|never)\s+"
        r"(?:recommend|suggest|show|find|order)\s+"
        r"(?:any\s+)?(?:food|dishes|meals|restaurants)\b"
        r"|\b(?:weather only|only weather|just weather|"
        r"no food recommendations|no food suggestions)\b",
        text,
        re.I,
    )

    if no_food:
        return True

    food_requested = re.search(
        r"\b(food|dishes?|meals?|restaurants?|eat|khana|"
        r"breakfast|lunch|dinner|snacks?|recommend|"
        r"suggest|order)\b|खाना|नाश्ता",
        text,
        re.I,
    )

    return not bool(food_requested)

def meal_advice(text):
    """An independent browsing brief can be searched without any item identifier."""
    if weather_only(text):
        return False
    return bool(browsing(text)
                and re.search(r"\b(?:breakfast|lunch|dinner|supper|meals?|food|khana|nashta|snacks?|weather|mausam|rainy|"
                              r"baarish|barish|garmi|sardi|eat|right now|time|evening|morning|tonight|options|"
                              r"something|recommend\w*|suggest\w*)\b|खाना|नाश्ता|मौसम", text, re.I)
                and not GROUP.search(text)
                and not re.search(r"\b(?:same|instead|again|usual|previous|those|them|that one|similar|last time|cart only)\b", text, re.I))


def validate_call(state, call):
    name = call["name"]
    args = arguments(call)
    if not isinstance(args, dict) or name not in INPUTS:
        raise ValueError("Unsupported tool")
    text = state["user_message"]
    selection = state.get("selection") or {}
    updates = {}
    if name == "search_restaurants":
        purpose = args.pop("purpose", "browse")
        quantity = args.pop("portions", 1)
        if type(quantity) is not int or not 1 <= quantity <= 25 or purpose not in {"browse", "fulfil", "meal", "dish", "recommend", "ambiguous"}:
            raise ValueError("Invalid search parameters")
        if args.get("dish_category") and args["dish_category"] not in PATTERNS:
            raise ValueError("Unknown category")
        count = re.search(rf"\bfor ({NUMBER})\b(?!\s*(?:min|rupees|rs|inr))|\b({NUMBER})\s+(?:portions?|plates?|servings?|people)\b", text.lower())
        leading = re.match(rf"^(?:please\s+)?(?:order|add|bring me|get me|send me)\s+({NUMBER})\s+", text.lower())
        if not leading:
            leading = re.match(rf"^({NUMBER})\s+(?:(?:veg|vegetarian|jain|mild|light) )?(?:meals?|plates?|lunches|dinners?)\b", text.lower())
        if count or leading:
            quantity = portion_count((count[1] or count[2]) if count else leading[1])
            if not 1 <= quantity <= 25:
                return stop("How many portions would you like (1 to 25)?")
        pair = re.search(r"\bfor (?:a )?(?:pair|couple)\b", text, re.I)
        if pair and not count and not leading:
            quantity = 2
        if browsing(text) and not selection:
            # A result count is independent of portions and the MCP candidate pool.
            if not count and not leading and not pair:
                quantity = 1
            args["limit"] = 20
            if meal_advice(text):
                # Meal slots are ranking context, never literal menu text.
                proposed = (args.get("dish_name") or "").strip().casefold()
                if (proposed not in text.casefold() or re.fullmatch(
                        r"(?:(?:suitable|vegetarian|veg|light|jain|spicy|mild|healthy) )?"
                        r"(?:dinner|lunch|breakfast|supper|food|meal|khana|snack)s?(?: options?)?", proposed)):
                    args.pop("dish_name", None)
                args.pop("city", None)  # current text or authenticated profile supplies it
            for key in ("restaurant_name", "cuisine"):
                if args.get(key) and args[key].casefold() not in text.casefold():
                    args.pop(key)
            args.pop("dish_category", None)
            if not re.search(r"\b(?:price per|per (?:item|dish|plate)|item price|each|between)\b", text, re.I):
                args.pop("min_price", None)
                args.pop("max_price", None)
            if not re.search(r"\b(?:under|within|below|budget|max|limit|upto|up to|se kam|ke andar)\b|₹", text, re.I):
                args.pop("max_total", None)
            if state.get("detected_budget") is not None:
                args["max_total"] = state["detected_budget"]
            if not re.search(r"\b(?:minutes?|mins?|hours?)\b", text, re.I):
                args.pop("max_eta_minutes", None)
            if not re.search(r"\b(?:mild\w*|spicy|teekha|tikha|hot|spice (?:level )?\d)\b", text, re.I):
                args.pop("min_spice", None)
                args.pop("max_spice", None)
        for category, pattern in PATTERNS.items():
            if re.search(pattern, text, re.I):
                args["dish_category"] = category
                break
        if args.get("dish_category") == "dessert" and re.fullmatch(r"desserts?|sweets?", args.get("dish_name") or "", re.I):
            args.pop("dish_name")
        if args.get("dish_category") == "dessert" and re.fullmatch(r"desserts?", args.get("cuisine") or "", re.I):
            args.pop("cuisine")
        if not selection and (args.get("dish_name") or not args.get("restaurant_name")):
            target = requested_name(text, args.get("dish_name", ""))
            if target is None:
                return stop("Which one of the dishes would you like me to check first?")
            if target:
                args["dish_name"] = target
        if not selection and not state.get("server_lookup") and constrained_meal(state):
            purpose = "meal"
        # Reconstruct explicit rating bounds in search_filters. Ranking alone has no floor.
        if not selection:
            args.pop("min_rating", None)
        prior = selection.get("args", {})
        if selection:
            # A model can broaden the kind of dish only for a read-only alternative.
            if any(prior.get(k) and args.get(k) != prior[k] for k in (
                    "dish_name", "restaurant_name", "cuisine", "dish_category")):
                purpose = "browse"
            for k in ("veg_only", "jain_only", "max_eta_minutes", "min_spice", "max_spice", "min_rating", "city", "min_price", "max_price", "max_total"):
                if k in prior:
                    args[k] = prior[k]
            args["exclude_allergens"] = sorted(set(prior.get("exclude_allergens") or []) |
                                               set(args.get("exclude_allergens") or []))
            quantity = selection["quantity"]
        args = schemas.SearchRestaurantsInput.model_validate(args, strict=True).model_dump(exclude_none=True)
        args = search_filters(text, args)
        args["limit"] = min(20, args.get("limit", 10))
        if args.get("city", state["user"]["city"]).casefold() != state["user"]["city"].casefold():
            return stop("I can only order in your profile city. Which local dish would you like?")
        browse = browsing(text)
        explicit = re.match(r"^(?:please\s+)?(?:order|bring me|get me|send me|add)\s+", text.strip(), re.I)
        if explicit and purpose not in {"recommend", "ambiguous", "dish"} and not browse and not selection and not re.search(r"\b(if|whether|maybe|later|not|never)\b|\?", text, re.I):
            purpose = "fulfil"
        meal = bool(re.search(r"\b(meals?|lunch|dinner|breakfast|food|supper|khana)\b", text, re.I))
        if purpose == "fulfil":
            purpose = "dish" if args.get("dish_name") else "meal"
        if (browse or conflict_reason(state) or re.search(
                r"\b(if|whether|maybe|later|never|advice|thoughts|could try|should|would|can i|what|which|how|why)\b", text, re.I)
                or GROUP.search(text) and not count and not leading and quantity == 1):
            purpose = "recommend" if re.search(r"\b(recommend|suggest)", text, re.I) else "browse"
        if re.search(r"\b(no (?:order|cart|food|meal|jain|veg|vegetarian)|not yet|no purchase|no need to (?:order|add)|not ordering|just advice)\b", text, re.I):
            purpose = "browse"
        if purpose == "meal" and not (meal or args.get("dish_category") or args.get("restaurant_name")
                                      or args.get("dish_name") or re.search(
                                          r"\b(something|anything|choose|pick|surprise|any|snack)\b", text, re.I)):
            purpose = "ambiguous"
        if purpose == "dish" and not args.get("dish_name"):
            purpose = "ambiguous"
        updates["selection"] = {
            "purpose": purpose,
            "quantity": quantity, "args": args, "light": bool(re.search(r"\b(light|halka)\b", text, re.I)),
            "meal": (meal or meal_advice(text)) and not args.get("dish_category"),
            "order": bool(purpose in {"meal", "dish"} and not browse and not state.get("search_reason")
                          and (not selection or selection["order"])),
        }
    elif name == "add_to_cart":
        if ((not selection.get("reference") and conflict_reason(state))
                or not selection.get("order") or state.get("search_reason")):
            return stop(grounded_reply(state, ""))
        ranked = options(state)[:8]
        args["dish_id"] = resolve(args.get("dish_id"), [d for d, _ in ranked])
        selected = next(((d, total) for d, total in ranked if d["id"] == args.get("dish_id")), None)
        if not selected or args.get("quantity") != selection["quantity"]:
            readonly = {**state, "selection": {**selection, "order": False}}
            return stop("I couldn't verify that dish and quantity. " + grounded_reply(readonly, ""))
        dish, total = selected
        cart = state["current_cart"]
        if cart.get("items") and not selection.get("replace_id"):
            return stop("Your cart already contains items. Would you like to review the cart first?")
        updates["verify_add"] = {
            "dish_id": dish["id"], "quantity": selection["quantity"], "total": total,
            "price": dish["price"], "eta": dish["eta_minutes"], "restaurant_id": dish["restaurant_id"],
            "spice": dish["spice_level"], "veg_type": dish["veg_type"], "jain": dish["jain_friendly"],
            "allergens": sorted(dish.get("allergens") or []),
        }
    elif name in {"update_cart_item", "remove_from_cart"}:
        if browsing(text) or selection or state.get("intent") not in {"cart", "quantity"} or args.get("dish_id") not in {
                item["dish_id"] for item in state["current_cart"].get("items", [])}:
            return stop("Which item in your cart should I change?")
    elif name == "preview_order" and state.get("intent") != "checkout":
        return stop("Would you like a preview of your current cart?")
    elif name == "get_menu":
        eligible = [r for r in state.get("restaurants_found", []) if r.get("is_open")
                    and r.get("city") == state["user"]["city"]]
        rid = resolve(args.get("restaurant_id"), eligible)
        if not selection or not rid:
            return stop("Which local restaurant did you mean? Please specify its exact name or ID."
                        + ("\n" + grounded_reply(state, "") if selection else ""))
        args["restaurant_id"] = rid
        if args.get("include_incompatible"):
            raise ValueError("Incompatible menu")
    validated = INPUTS[name].model_validate(args, strict=True).model_dump(exclude_none=True, exclude_unset=True)
    return {**action(name, validated, call["id"]), **updates}


def decision(state, calls):
    if len(calls) != 1:
        return stop("Please choose one action at a time. Which would you like first?")
    try:
        return validate_call(state, calls[0])
    except (ValidationError, TypeError, ValueError, KeyError):
        return {**stop("I couldn't verify the request. Which dish or cart item did you mean?"),
                "invalid_arguments": calls[0].get("name") in INPUTS}


def matches_selection(expected, cart):
    items = cart.get("items") or []
    if len(items) != 1:
        return False
    item = items[0]
    return (cart.get("total") == expected["total"] and cart.get("within_budget", True)
            and cart.get("estimated_eta_minutes") == expected["eta"]
            and cart.get("restaurant_id") == expected["restaurant_id"]
            and item.get("dish_id") == expected["dish_id"] and item.get("quantity") == expected["quantity"]
            and item.get("unit_price") == expected["price"] and item.get("spice_level") == expected["spice"]
            and item.get("veg_type") == expected["veg_type"] and item.get("jain_friendly") == expected["jain"]
            and sorted(item.get("allergens") or []) == expected["allergens"])


def complete_add(state):
    """Only the validated add result can advance to read-back and preview."""
    expected = state["verify_add"]
    cart = state.get("current_cart") or {}
    last = state["tool_trace"][-1]
    if last["status"] != "ok" or not matches_selection(expected, cart):
        return stop("I could not verify the cart against the selected dish and price. Please review the cart.")
    if last["tool_name"] == "add_to_cart":
        return action("view_cart", {}, "check_cart")
    if last["tool_name"] == "view_cart":
        return action("preview_order", {}, "review_cart")
    return stop("Please review your cart before checkout.")


def observation(state, rows):
    candidates = options({**state, "restaurants_found": rows})
    return {"choices": [
        {**{k: d[k] for k in ("id", "name", "restaurant_id", "restaurant_name", "rating", "veg_type", "spice_level", "eta_minutes")},
         "checkout_total": total, "quantity": state["selection"]["quantity"]}
        for d, total in candidates[:8]]}


def browsing(text):
    return bool(BROWSE.search(text) or re.search(r"\b(what (?:should|can|could) i eat|kya khau|kya khaun|kya khana)\b", text, re.I) or re.search(r"दिखा|बताओ|सुझा|विकल्प|मत जोड़|नहीं जोड़", text) or re.search(
        r"\b(dikhao|batao|sujhao|maybe|unsure|compare|comparison|menu|prices?|information|show|list|don.t|do not|just looking|sirf|mat karo|only show)\b",
        text, re.I))


GROUP = re.compile(r"\b(group|party|team|family|office|friends|guests|crowd|everyone|several|doston)\b", re.I)


DISH = re.compile(r"\b(rice|biryani|pizza|pasta|dosa|thali|curry|burger|sandwich|noodles|paratha|idli|wrap|dal|paneer)\b", re.I)
CUISINE = re.compile(r"\b(chinese|italian|punjabi|indian|thai|mexican|japanese)\b", re.I)


def searchable(text):
    if weather_only(text):
        return False
    # A request to justify weather-based picks is still a food search.
    if (meal_advice(text) and re.search(r"\bweather\b", text, re.I)
            and re.search(r"\b(recommend|suggest|find|show)\b", text, re.I)):
        return True
    if GROUP.search(text) or re.search(r"\b(what is|explain|define|why|previous|same as|again)\b", text, re.I):
        return False
    filters = search_filters(text, {})
    return bool(meal_advice(text) or re.match(r"^(?:please )?(?:order|add|bring me|get me|send me)\s+", text, re.I)
                or DISH.search(text) or CUISINE.search(text) or set(filters) - {"open_only", "city"} or
                any(re.search(pattern, text, re.I) for pattern in PATTERNS.values()) or
                re.search(r"\b(breakfast|meal|dinner|lunch|supper|food|khana|nashta|"
                          r"snacks?|allergic|allergy)\b",
                          text, re.I))


def required_search(state):
    """Run a real lookup if the corrective inference also omits search."""
    text = state["user_message"]
    args = {"purpose": "browse"}
    for category, pattern in PATTERNS.items():
        if re.search(pattern, text, re.I):
            args["dish_category"] = category
            break
    if dish := DISH.search(text):
        args["dish_name"] = dish[1]
    simple = re.fullmatch(rf"(?:please )?(?:order|add|get me|send me|bring me) (?:{NUMBER} |a |an )?([a-z]+(?: [a-z]+){{0,3}}?)(?: please)?[.!]?", text.strip(), re.I)
    if simple and not re.search(r"\b(something|anything|meal|food|dinner|breakfast|lunch|under|without|free|for)\b", text, re.I) and not args.get("dish_category"):
        args["dish_name"] = simple[1]
    if cuisine := CUISINE.search(text):
        args["cuisine"] = cuisine[1]
    qty = re.search(rf"\b({NUMBER})\s+(?:portions?|people|servings?|plates?)\b|\bfor ({NUMBER})\b", text.lower())
    if qty:
        args["portions"] = portion_count(qty[1] or qty[2])
    update = decision({**state, "server_lookup": True}, [{"name": "search_restaurants", "arguments": json.dumps(args), "id": "required_search"}])
    if update.get("selection"):
        # A broad lookup cannot infer a specific dish or permission to add it.
        plan = update["selection"]
        delegated = re.search(r"\b(something|anything|you (choose|pick)|any (meal|dish))\b", text, re.I)
        plan["order"] = bool(plan["order"] and delegated and not re.search(r"\b(or|except|unless)\b", text, re.I))
        plan["server_lookup"] = True
    return update


def completion_hint(state):
    if (state.get("completion_checked") or state.get("search_reason") or state.get("verify_add")
            or state.get("order_preview") or state.get("food_plan") or state.get("resolved_tool")):
        return None
    text = state.get("user_message", "")
    trace = state.get("tool_trace") or []
    if any(t.get("status") != "ok" or t.get("tool_name") not in {"search_restaurants", "get_menu"} for t in trace):
        return None
    plan = state.get("selection")
    if plan:
        if (not plan["order"] or browsing(text) or (state.get("current_cart") or {}).get("items")
                or not options(state) or state.get("tool_loop_count", 0) + 3 > state.get("max_tool_loops", 6)):
            return None
        return ("The requested fulfilment is unfinished. The cart is empty. The user already authorized "
                "selection. Review the preceding verified choices and use add_to_cart with one exact ID and "
                "the requested quantity if suitable. No pre-cart question. Never place an order.")
    if state.get("intent") == "search" and not trace and searchable(text):
        return ("Search now using search_restaurants with the profile and requested restrictions. "
                "Default to one portion. Use browse unless the user clearly delegated fulfilment.")


def describe(state, dish, total, qty):
    from backend.services.eta import calculate_delivery_fee, calculate_taxes
    subtotal = qty * dish["price"]
    fee = calculate_delivery_fee(dish["distance_km"], subtotal)
    cap = state.get("active_budget_limit")
    remaining = f", INR {cap-total:.2f} left" if cap is not None else ""
    diet = "Jain-compatible" if dish["jain_friendly"] else dish["veg_type"]
    listed = ", ".join(dish.get("allergens") or []) or "none listed"
    return (f"{qty} x {dish['name']} from {dish['restaurant_name']} (INR {total:.2f} including fees and tax, "
            f"{dish['eta_minutes']} min). {diet}, allergens: {listed}, spice {dish['spice_level']}/5, "
            f"rating {dish['rating']}/5. Food {subtotal:.2f} + delivery {fee:.2f} + GST {calculate_taxes(subtotal):.2f}{remaining}.")


def grounded_reply(state, text):
    """Only catalogue data can supply dish suggestions, totals or alternatives."""
    reason = state.get("search_reason")
    if (state.get("selection") or {}).get("conflict"):
        if state.get("no_match") or not options(state):
            return reason + " I found no verified alternative with your other constraints."
    if state.get("no_match"):
        return (reason or "No matching option was found in the catalogue.") + (
            " Would you like to try another dish within your dietary restrictions and budget?")
    if state.get("selection"):
        choices = options(state)[:8]
        if not choices and reason:
            return reason + " I found no verified alternative."
        if not choices:
            return "I couldn't verify a match for all your constraints. Would you like to try a different dish?"
        chosen = choices[:3]
        qty = state["selection"]["quantity"]
        lines = [describe(state, d, total, qty) for d, total in chosen[:3]]
        if reason:
            change = " If you want a different category instead: " if state["selection"].get("alternative") else " Verified alternative: "
            return reason + change + "\n".join(lines)
        if state["selection"]["order"]:
            return "I found a match but couldn't complete the cart update. Your cart is unchanged.\n" + lines[0]
        if state.get("language") == "Roman Hinglish":
            return "Aapke filters ke hisaab se: " + "\n".join(lines) + "\nKaunsa chahiye?"
        return "I recommend " + "\n".join(lines) + "\nWould you like one of these?"
    if text.strip() in {"Which city are you in?", "Which dish would you like?", "How many people is this for?"}:
        return text.strip()
    if GROUP.search(state.get("user_message", "")):
        return "How many people should I search for?"
    if state.get("intent") in {"cart", "quantity", "checkout"}:
        return "Please review your cart. Which item or quantity would you like to change?"
    if state.get("language") == "Roman Hinglish":
        return "Aap kaunsi dish ya cuisine dekhna chahenge?"
    if state.get("language") == "Hindi":
        return "आप कौन सा व्यंजन देखना चाहेंगे?"
    return "Which dish or cuisine should I check with your current dietary restrictions and budget?"
