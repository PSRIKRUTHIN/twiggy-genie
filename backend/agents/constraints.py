"""Tighten tool filters from explicit constraints in the current turn."""
import re

from backend.models.entities import SUPPORTED_CITIES
from backend.services.allergens import mentions, normalize


def search_filters(text, arguments):
    args = {key: value for key, value in arguments.items() if value is not None}
    text = re.sub(r"[\u2010-\u2015]", "-", text.lower())
    args["open_only"] = True
    for city in SUPPORTED_CITIES:
        if re.search(r"\b" + re.escape(city.lower()) + r"\b", text):
            args["city"] = city
            break
    if re.search(r"\bjain\b", text):
        args["jain_only"] = True
    if re.search(r"(?<!non )(?<!non-)\b(?:veg|vegetarian)\b", text):
        args["veg_only"] = True
    allergens = normalize(args.get("exclude_allergens")) | mentions(text)[1]
    if allergens:
        args["exclude_allergens"] = sorted(allergens)
    for value in re.findall(r"\b(?:under|within|max|below|in)\s+(\d+)\s*min", text):
        args["max_eta_minutes"] = min(int(value), args.get("max_eta_minutes", 180))
    rating = re.search(r"\brat(?:ed|ing)\s+(?:above|at least|over|min(?:imum)?)\s*(\d(?:\.\d+)?)", text)
    if rating:
        threshold = float(rating[1]) + (0.000001 if re.search(r"above|over", rating[0]) else 0)
        args["min_rating"] = max(threshold, args.get("min_rating", 0))
    if re.search(r"\b(mild|not spicy|non[- ]spicy)\b", text):
        args["max_spice"] = min(2, args.get("max_spice", 5))
    elif re.search(r"\bspicy\b", text):
        args["min_spice"] = max(3, args.get("min_spice", 0))
    return args


def no_match_message(state):
    language = state.get("language")
    if language == "Roman Hinglish":
        return "In sharton mein koi dish nahi mili. Isi diet aur budget mein doosri cuisine dekhein?"
    if language == "Hindi":
        return "इन शर्तों में कोई व्यंजन नहीं मिला। इसी आहार और बजट में कोई और व्यंजन देखें?"
    return ("No open restaurant matched all your filters and checkout limit. "
            "Would you like a different cuisine with the same dietary restrictions and budget?")
