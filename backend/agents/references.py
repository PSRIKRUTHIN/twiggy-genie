"""Resolve explicit follow-ups against a user-owned conversation and live cart."""
import re

from backend.agents.planner import action, options, stop


def remember(state, reply, selected=None):
    plan = state.get("selection") or state.get("food_plan")
    if not plan or "args" not in plan:
        if state.get("direct_cart") or (plan or {}).get("update"):
            return state.get("displayed", {})
        if (state.get("current_cart") or {}).get("items"):
            return {**state.get("displayed", {}), "choices": []}
        return {}
    filters = {k: v for k, v in plan["args"].items() if k in {
        "veg_only", "jain_only", "max_eta_minutes", "exclude_allergens", "min_spice",
        "max_spice", "min_rating", "max_price", "max_total", "city", "cuisine", "dish_category"}}
    shown = []
    if selected is not None:
        shown = [(i, {k: d[k] for k in ("id", "name", "restaurant_name")})
                 for i, (d, _) in enumerate(selected)]
        if state.get("active_budget_limit") is not None:
            filters["max_total"] = state["active_budget_limit"]
    elif not state.get("current_cart", {}).get("items"):
        for d, total in options({**state, "selection": plan}):
            label = f"{d['name']} from {d['restaurant_name']} (INR {total:.2f}"
            if label in reply:
                shown.append((reply.index(label), {k: d[k] for k in ("id", "name", "restaurant_name")}))
    return {"choices": [d for _, d in sorted(shown, key=lambda x: x[0])], "filters": filters,
            "quantity": plan["quantity"], "city": state["user"]["city"]}


def follow_up(state):
    text = state.get("user_message", "").strip().lower().rstrip(".!")
    cart = state.get("current_cart") or {}
    items = cart.get("items", [])
    saved = state.get("displayed") or {}
    if re.fullmatch(r"(?:please )?(?:(?:show|view|check)(?: me)? (?:my |the )?(?:current )?cart|"
                    r"(?:keep |set )?(?:the )?(?:budget|total) (?:under|below|within) (?:inr |₹)?\d+)", text):
        return {**action("view_cart", {}, "read_cart"), "direct_cart": True}
    if re.fullmatch(r"(?:please )?remove (?:the )?(?:previous|last) item", text):
        if len(items) != 1:
            return stop("Which current cart item should I remove?")
        return action("remove_from_cart", {"dish_id": items[0]["dish_id"]}, "remove")
    ordinal = re.fullmatch(r"(?:please )?(?:add|select|choose|order) (?:the )?(first|second|third|1st|2nd|3rd)"
                           r"(?: one| option| dish)?(?: to (?:my |the )?cart)?", text)
    usual = re.fullmatch(r"(?:please )?(?:order|bring|get)(?: me)? my usual(?: dinner| meal| lunch)?", text)
    replace = re.fullmatch(r"replace (?:the )?([\w ]+) with something (?:less spicy|milder)", text)
    if not (ordinal or usual or replace):
        return None
    if items and not replace:
        return stop("Your cart already contains items. Would you like to review it first?")
    filters = dict(saved.get("filters", {})) if not usual else {}
    qty = saved.get("quantity", 1)
    plan = dict(args=filters, order=True, light=False, purpose="dish", reference=True)
    if ordinal:
        index = ("first second third 1st 2nd 3rd".split().index(ordinal[1]) % 3)
        if (not state.get("user") or saved.get("city") != state["user"].get("city")
                or index >= len(saved.get("choices", []))):
            return stop("Which dish should I search for? I have no current option at that position.")
        dish = saved["choices"][index]
        filters.update(dish_name=dish["name"], restaurant_name=dish["restaurant_name"])
        plan["target_id"] = dish["id"]
    elif usual:
        previous = (state.get("preference_memory") or {}).get("usual_order") or {}
        if len(previous.get("items", [])) != 1:
            return stop("Which dish should I use for your usual meal?")
        item = previous["items"][0]
        filters.update(dish_name=item["dish_name"], restaurant_name=previous["restaurant_name"])
        qty = item["quantity"]
        plan["target_id"] = item["dish_id"]
    else:
        if len(items) != 1 or not re.search(r"\b" + re.escape(replace[1]) + r"\b", items[0]["dish_name"], re.I):
            return stop("Which cart item do you want to replace?")
        old = items[0]
        if old["spice_level"] <= 0:
            return stop("That item already has the lowest listed spice level.")
        filters.update(max_spice=min(filters.get("max_spice", 5), old["spice_level"] - 1))
        filters.pop("min_spice", None)
        plan.update(replace_id=old["dish_id"], meal=True, light=True)
        qty = old["quantity"]
    plan["quantity"] = qty
    return {**action("search_restaurants", filters, "reference_lookup"), "selection": plan}


def cart_reply(state):
    if state["tool_trace"][-1]["status"] != "ok":
        return stop("I couldn't verify the current cart.")
    cart = state["current_cart"]
    items = ", ".join(f"{i['quantity']} x {i['dish_name']}" for i in cart["items"])
    cap = cart.get("budget_limit")
    limit = f" Budget INR {cap:.2f}." if cap is not None else ""
    warning = "" if cart.get("within_budget", True) else " Over budget. Checkout is blocked."
    return stop(f"{items or 'Cart empty'}. Total INR {cart['total']:.2f}.{limit}{warning}")
