"""Project a single validated ranking into chat, cards and conversation references."""
import re

from backend.agents.ordering import NUMBER, portion_count, rank
from backend.services.eta import calculate_delivery_fee, calculate_taxes


def result_count(text):
    match = re.search(rf"\b(?:best|top|up to|show me|suggest|recommend|only)\s+({NUMBER})\b"
                      rf"|\b({NUMBER})\s+(?:matching )?(?:options?|dishes|results?)\b", text.lower())
    return min(20, portion_count(match[1] or match[2]) or 3) if match else 3


def recommendations(state, plan):
    ranked = rank({**state, "food_plan": plan})
    # Offer restaurant variety first, then distinct menu variants.
    first, more = {}, []
    for pair in ranked:
        rid = pair[0]["restaurant_id"]
        if rid in first:
            more.append(pair)
        else:
            first[rid] = pair
    selected = [*first.values(), *more][:result_count(state["user_message"])]
    restaurants = {r["id"]: r for r in state["restaurants_found"]}
    cards = []
    qty = plan["quantity"]
    intro = ("Aapke liye ye options mile. Delivery aur GST total mein included hain."
             if state.get("language") == "Roman Hinglish"
             else "Here are the matches I found. Totals include delivery and GST.")
    if state.get("language") == "Hindi":
        intro = "आपकी पसंद से मेल खाते विकल्प मिले हैं। कुल कीमत में डिलीवरी और GST शामिल हैं।"
    context = state.get("weather_context") or {}
    text = state["user_message"]
    if re.search(r"\b(weather|rainy?|temperature|mausam|barish|baarish|garmi|sardi)\b|मौसम", text, re.I):
        if context.get("available"):
            if context.get("temperature_c") is not None and context.get("sky"):
                intro += (f" {context['city']} · {context['sky']}, {context['temperature_c']:g}°C"
                          f" at {context['observed_at'][-5:]} IST (Open-Meteo).")
            else:
                intro += f" Local conditions are {context['condition']}."
        else:
            intro += " I couldn't verify the weather, so I used your preferences and the time of day."
    if context.get("meal_slot") and re.search(r"\b(now|time|abhi)\b", text, re.I):
        intro += f" Current meal period (IST) · {context['meal_slot']}."
    if state.get("search_reason"):
        intro = state["search_reason"] + " Here are alternatives within the remaining limits."
    avoided = sorted(set(state["user"].get("allergens", [])) | set(plan["args"].get("exclude_allergens", [])))
    if avoided:
        allergens = ", ".join(a.replace("_", " ") for a in avoided)
        intro += (f" Menu mein {allergens} listed nahi hai. Cross-contact restaurant se confirm kar lein."
                  if state.get("language") == "Roman Hinglish"
                  else f" These dishes don't list {allergens}. Please confirm cross-contact risks with the restaurant.")
    if qty > 1:
        intro += f" Totals are for {qty} portions."
    lines = [intro, "", "| Restaurant | Dish | Dish rating | Spice | Item price | Delivery | GST | Final payable (INR) | Dish ETA | Diet |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for dish, total in selected:
        rest = restaurants[dish["restaurant_id"]]
        subtotal = round(qty * dish["price"], 2)
        fee = calculate_delivery_fee(dish["distance_km"], subtotal)
        tax = calculate_taxes(subtotal)
        row = {**dish, "restaurant_name": rest["name"], "estimated_total": total, "delivery_fee": fee, "taxes": tax}
        cards.append({**rest, "matching_dishes": [row]})
        lines.append(f"| {rest['name']} | {dish['name']} | {dish['rating']}/5 | {dish['spice_level']}/5 "
                     f"| ₹{dish['price']:,.2f} | ₹{fee:,.2f} | ₹{tax:,.2f} | ₹{total:,.2f} | {dish['eta_minutes']} min | "
                     f"{dish['veg_type']}{' · Jain' if dish['jain_friendly'] else ''} |")
    if context.get("meal_slot") and re.search(r"\b(weather|mausam)\b", text, re.I) and re.search(
            r"\b(why|explain|kyun)\b", text, re.I):
        lines.extend(["", "**Why these dishes**", ""])
        for dish, _ in selected:
            name = dish["name"]
            slot = context["meal_slot"].lower()
            if re.search("soup|curry|dal|khichdi|sambar|noodles", name, re.I):
                style = "a warm, comforting choice"
            elif re.search("salad|curd|raita|lassi", name, re.I):
                style = "a refreshing choice"
            elif re.search("rice|biryani|thali|paratha|bowl", name, re.I):
                style = "a filling option"
            else:
                style = "a milder option" if dish["spice_level"] <= 2 else "a flavourful option"
            timing = {
                "breakfast": "to start the morning",
                "lunch": "for a midday break",
                "evening snacks": "to share before dinner",
                "dinner": "for an evening meal",
                "late night": "for a late supper",
            }.get(slot, f"for {slot}")
            reason = f"{style} {timing} with spice at {dish['spice_level']}/5"
            if context.get("available"):
                condition = context["condition"]
                if condition in ("cool", "rainy"):
                    reason += (", especially comforting in this weather" if "warm" in style
                               else f". I'd serve it warm in {condition} weather" if "refreshing" not in style
                               else f". Pair it with a warm drink in {condition} weather")
                elif condition == "hot":
                    reason += (", particularly refreshing in the heat" if "refreshing" in style
                               else ". I'd keep the portion light in the heat")
                elif context.get("temperature_c") is not None:
                    reason += f". At {context['temperature_c']:g}°C, I prioritised meal fit over heat or cold"
            lines.append(f"- **{name}** — {reason}.")
    return selected, cards, "\n".join(lines)
