
"""Project a validated ranking into chat, cards and conversation references."""

import re

from backend.agents.ordering import NUMBER, portion_count, rank
from backend.services.eta import calculate_delivery_fee, calculate_taxes


def result_count(text):
    match = re.search(
        rf"\b(?:best|top|up to|show me|suggest|recommend|only)\s+({NUMBER})\b"
        rf"|\b({NUMBER})\s+(?:matching )?(?:options?|dishes|results?)\b",
        text.lower(),
    )

    return (
        min(20, portion_count(match[1] or match[2]) or 3)
        if match else 3
    )


def normalize_dish_name(name):
    """Group portion variants of the same dish."""

    name = re.sub(r"\([^)]*\)", "", name.lower())

    name = re.sub(
        r"\b(regular|large|small|medium|combo|family pack|half|full)\s*$",
        "",
        name,
    )

    return " ".join(name.split())


def select_diverse_dishes(ranked, limit):
    """Prefer distinct dishes and restaurants without changing safety filters."""

    selected = []
    used_indices = set()
    used_names = set()
    used_restaurants = set()

    # First prefer unique dishes from different restaurants.
    for index, pair in enumerate(ranked):
        dish, _ = pair

        name = normalize_dish_name(dish["name"])
        rid = dish["restaurant_id"]

        if name in used_names or rid in used_restaurants:
            continue

        selected.append(pair)
        used_indices.add(index)
        used_names.add(name)
        used_restaurants.add(rid)

        if len(selected) >= limit:
            return selected

    # Then allow the same restaurant for different dishes.
    for index, pair in enumerate(ranked):

        if index in used_indices:
            continue

        dish, _ = pair
        name = normalize_dish_name(dish["name"])

        if name in used_names:
            continue

        selected.append(pair)
        used_indices.add(index)
        used_names.add(name)

        if len(selected) >= limit:
            return selected

    # Finally allow variants if distinct options are insufficient.
    for index, pair in enumerate(ranked):

        if index in used_indices:
            continue

        selected.append(pair)
        used_indices.add(index)

        if len(selected) >= limit:
            break

    return selected


def explain_dish(dish, total, context):
    """Generate dish-specific explanations from verified menu data."""

    name = dish["name"].lower()
    spice = dish["spice_level"]

    slot = context.get("meal_slot", "").lower()
    condition = context.get("condition", "unavailable")

    weather_available = context.get("available", False)

    cool_weather = (
        weather_available
        and condition in ("cool", "rainy")
    )

    hot_weather = (
        weather_available
        and condition == "hot"
    )

    # Dish-specific explanations.
    if "khichdi" in name:

        reason = (
            "A comforting rice-and-lentil-style meal "
            "that can be enjoyed warm"
        )

        if slot == "late night":
            reason += ", suitable if you prefer a simple late supper"

    elif "soup" in name:

        reason = (
            "A warm, broth-style option "
            "if you prefer a less substantial meal"
        )

        if cool_weather:
            reason += " during the cool or rainy conditions"

    elif "prawn" in name or "shrimp" in name:

        reason = "A seafood option for someone craving a savoury meal"

        if "curry" in name and cool_weather:
            reason += ", with a curry that can be enjoyed warm"

    elif "biryani" in name:

        reason = (
            "A substantial rice-based meal "
            "for a more filling food preference"
        )

    elif "dal" in name:

        reason = (
            "A lentil-based dish that can be enjoyed warm "
            "as part of a simple meal"
        )

    elif "sambar" in name:

        reason = (
            "A savoury lentil-based preparation "
            "that suits a warm meal"
        )

    elif "curry" in name:

        reason = (
            "A gravy-based dish for someone "
            "looking for a flavourful meal"
        )

    elif "salad" in name:

        reason = (
            "A refreshing option if you prefer "
            "something other than a hot cooked meal"
        )

        if hot_weather:
            reason += " during the hot conditions"

    elif re.search(r"\b(curd|raita|lassi)\b", name):

        reason = (
            "A refreshing dairy-based choice "
            "if you prefer a cool accompaniment"
        )

    elif "noodles" in name:

        reason = (
            "A savoury noodle-based option "
            "for a quick meal"
        )

    elif "dosa" in name or "idli" in name:

        reason = (
            "A traditional South Indian option "
            "for a familiar meal"
        )

    elif "paratha" in name or "roti" in name:

        reason = (
            "A bread-based option "
            "for a more substantial meal"
        )

    elif "thali" in name:

        reason = (
            "A meal-style selection "
            "for someone wanting a fuller serving"
        )

    elif "rice" in name or "bowl" in name:

        reason = (
            "A rice or bowl-style option "
            "for a satisfying meal"
        )

    elif "sandwich" in name:

        reason = (
            "A convenient handheld option "
            "if you prefer a simpler meal"
        )

    elif "pizza" in name or "burger" in name:

        reason = (
            "A casual comfort-food option "
            "if you prefer a substantial snack or meal"
        )

    else:

        reason = (
            f"An option matching your requested food preferences "
            f"with a menu rating of {dish['rating']}/5"
        )

    # Weather suitability.
    if cool_weather and re.search(
        r"khichdi|biryani|dal|sambar|noodles|paratha|roti",
        name,
    ):
        reason += (
            f". It can be served warm in the "
            f"{condition} weather"
        )

    elif hot_weather and re.search(
        r"curry|biryani|thali|paratha",
        name,
    ):
        reason += (
            ". A smaller serving may be preferable "
            "if you want a lighter meal in the heat"
        )

    # Explain actual spice level.
    if spice <= 1:

        reason += (
            f". Its very mild spice level ({spice}/5) "
            "suits a low-spice preference"
        )

    elif spice == 2:

        reason += (
            ". Its mild spice level (2/5) "
            "offers some flavour without high menu-rated heat"
        )

    elif spice == 3:

        reason += (
            ". Its moderate spice level (3/5) "
            "offers a balance between mild and spicy"
        )

    elif spice >= 4:

        reason += (
            f". Its high spice level ({spice}/5) "
            "is better suited to someone who enjoys spicy food"
        )

        if slot == "late night":
            reason += (
                ", although a milder option may be preferable "
                "close to bedtime"
            )

    # Portion suitability.
    if slot == "late night" and re.search(
        r"\b(large|family pack)\b",
        name,
    ):
        reason += (
            ". The listed large portion may be more "
            "than you want for a late supper"
        )

    # Verified price and ETA.
    reason += (
        f". The estimated payable amount is ₹{total:,.2f}, "
        f"including delivery and GST, "
        f"with an ETA of {dish['eta_minutes']} minutes"
    )

    return reason.rstrip(".") + "."


def recommendations(state, plan):

    ranked = rank({
        **state,
        "food_plan": plan,
    })

    selected = select_diverse_dishes(
        ranked,
        result_count(state["user_message"]),
    )

    restaurants = {
        r["id"]: r
        for r in state["restaurants_found"]
    }

    cards = []
    qty = plan["quantity"]

    intro = (
        "Aapke liye ye options mile. "
        "Delivery aur GST total mein included hain."
        if state.get("language") == "Roman Hinglish"
        else
        "Here are the matches I found. "
        "Totals include delivery and GST."
    )

    if state.get("language") == "Hindi":

        intro = (
            "आपकी पसंद से मेल खाते विकल्प मिले हैं। "
            "कुल कीमत में डिलीवरी और GST शामिल हैं।"
        )

    context = state.get("weather_context") or {}
    text = state["user_message"]

    weather_requested = re.search(
        r"\b(weather|rainy?|temperature|mausam|barish|"
        r"baarish|garmi|sardi)\b|मौसम",
        text,
        re.I,
    )

    if weather_requested:

        if context.get("available"):

            if (
                context.get("temperature_c") is not None
                and context.get("sky")
            ):

                # Use the actual weather provider.
                source = context.get("source")

                provider_label = (
                    f" ({source})"
                    if source else ""
                )

                observed = context.get("observed_at")

                time_label = (
                    f" at {observed[11:16]} IST"
                    if observed and len(observed) >= 16
                    else ""
                )

                intro += (
                    f" {context.get('city', 'Local weather')}"
                    f" · {context['sky']}, "
                    f"{context['temperature_c']:g}°C"
                    f"{time_label}{provider_label}."
                )

            else:

                intro += (
                    f" Local conditions are "
                    f"{context['condition']}."
                )

        else:

            intro += (
                " I couldn't verify the weather, "
                "so I used your preferences and the time of day."
            )

    if context.get("meal_slot") and re.search(
        r"\b(now|time|abhi)\b",
        text,
        re.I,
    ):

        intro += (
            f" Current meal period (IST) "
            f"· {context['meal_slot']}."
        )

    if state.get("search_reason"):

        intro = (
            state["search_reason"]
            + " Here are alternatives within the remaining limits."
        )

    avoided = sorted(
        set(state["user"].get("allergens", []))
        | set(plan["args"].get("exclude_allergens", []))
    )

    if avoided:

        allergens = ", ".join(
            a.replace("_", " ")
            for a in avoided
        )

        intro += (
            f" Menu mein {allergens} listed nahi hai. "
            "Cross-contact restaurant se confirm kar lein."
            if state.get("language") == "Roman Hinglish"
            else
            f" These dishes don't list {allergens}. "
            "Please confirm cross-contact risks with the restaurant."
        )

    if qty > 1:

        intro += f" Totals are for {qty} portions."

    lines = [
        intro,
        "",
        "| Restaurant | Dish | Dish rating | Spice | "
        "Item price | Delivery | GST | Final payable (INR) | "
        "Dish ETA | Diet |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|---|",
    ]

    for dish, total in selected:

        rest = restaurants[dish["restaurant_id"]]

        subtotal = round(
            qty * dish["price"],
            2,
        )

        fee = calculate_delivery_fee(
            dish["distance_km"],
            subtotal,
        )

        tax = calculate_taxes(subtotal)

        row = {
            **dish,
            "restaurant_name": rest["name"],
            "estimated_total": total,
            "delivery_fee": fee,
            "taxes": tax,
        }

        cards.append({
            **rest,
            "matching_dishes": [row],
        })

        lines.append(
            f"| {rest['name']} | {dish['name']} | "
            f"{dish['rating']}/5 | {dish['spice_level']}/5 "
            f"| ₹{dish['price']:,.2f} | ₹{fee:,.2f} | "
            f"₹{tax:,.2f} | ₹{total:,.2f} | "
            f"{dish['eta_minutes']} min | "
            f"{dish['veg_type']}"
            f"{' · Jain' if dish['jain_friendly'] else ''} |"
        )

    if selected and weather_requested and re.search(
        r"\b(why|explain|kyun)\b",
        text,
        re.I,
    ):

        lines.extend([
            "",
            "**Why these dishes**",
            "",
        ])

        for dish, total in selected:

            reason = explain_dish(
                dish,
                total,
                context,
            )

            lines.append(
                f"- **{dish['name']}** — {reason}"
            )

    return selected, cards, "\n".join(lines)
