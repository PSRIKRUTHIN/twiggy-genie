"""Tighten tool filters from explicit constraints in the current turn."""

import re

from backend.models.entities import SUPPORTED_CITIES
from backend.services.allergens import mentions, normalize


# Map alternative city names to supported canonical city names.
CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bangaluru": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
    "poona": "Pune",
}

for city in SUPPORTED_CITIES:
    CITY_ALIASES[city.lower()] = city


def extract_city(text):
    """Recognize supported cities and their common aliases."""

    text = (text or "").lower()

    for alias, canonical_city in sorted(
        CITY_ALIASES.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    ):
        if re.search(r"\b" + re.escape(alias) + r"\b", text):
            return canonical_city

    return None


def search_filters(text, arguments):
    args = {
        key: value
        for key, value in arguments.items()
        if value is not None
    }

    text = re.sub(r"[\u2010-\u2015]", "-", text.lower())

    text = (
        text.replace("मांसाहारी", "nonveg")
        .replace("तीखा", "spicy")
        .replace("कम मिर्च", "mild")
        .replace("शाकाहारी", "vegetarian")
        .replace("जैन", "jain")
    )

    text = (
        text.replace("मूंगफली से एलर्जी", "peanut allergy")
        .replace("मूंगफली के बिना", "without peanuts")
    )

    args["open_only"] = True

    # Recognize canonical city names and common aliases.
    city = extract_city(text)

    if city:
        args["city"] = city

    if re.search(r"\bjain\b", text):
        args["jain_only"] = True

    if re.search(
        r"(?<!non )(?<!non-)\b(?:veg|vegetarian)\b",
        text,
    ):
        args["veg_only"] = True

    allergens = (
        normalize(args.get("exclude_allergens"))
        | mentions(text)[1]
    )

    if allergens:
        args["exclude_allergens"] = sorted(allergens)

    for value in re.findall(
        r"\b(?:under|within|max|below|in)\s+(\d+)\s*min",
        text,
    ):
        args["max_eta_minutes"] = min(
            int(value),
            args.get("max_eta_minutes", 180),
        )

    rating = re.search(
        r"\brat(?:ed|ing)\s*"
        r"(?:of|is|above|at least|over|min(?:imum)?|>=|>)?"
        r"\s*([0-5](?:\.\d+)?)",
        text,
    )

    rating = rating or re.search(
        r"\b([0-5](?:\.\d+)?)\+?\s*"
        r"(?:stars?|/5\s+rating)\b",
        text,
    )

    if rating:
        threshold = float(rating[1]) + (
            0.000001
            if re.search(r"above|over", rating[0])
            else 0
        )

        args["min_rating"] = threshold

    spice = re.search(
        r"\bspice(?: level)?\s*(?:of |at least )?([0-5])\b",
        text,
    )

    if spice:
        args["min_spice"] = int(spice[1])

        if "at least" not in spice[0]:
            args["max_spice"] = int(spice[1])

    elif re.search(
        r"\b(mild|not spicy|non[- ]spicy)\b",
        text,
    ):
        args.pop("min_spice", None)
        args["max_spice"] = 2

    elif re.search(
        r"(?<!less )\b(?:spicy|tikha|teekha)\b",
        text,
    ):
        args.pop("max_spice", None)

        args["min_spice"] = (
            5
            if re.search(r"\b(?:very|extra) spicy\b", text)
            else 3
        )

    return args


def no_match_message(state):
    language = state.get("language")

    if language == "Roman Hinglish":
        return (
            "In sharton mein koi dish nahi mili. "
            "Isi diet aur budget mein doosri cuisine dekhein?"
        )

    if language == "Hindi":
        return (
            "इन शर्तों में कोई व्यंजन नहीं मिला। "
            "इसी आहार और बजट में कोई और व्यंजन देखें?"
        )

    return (
        "No open restaurant matched all your filters "
        "and checkout limit. "
        "Would you like a different cuisine with the "
        "same dietary restrictions and budget?"
    )


# Normalize transcribed money before the existing fee,
# duration and quantity checks.

_HUNDREDS = {
    word: number
    for number, words in enumerate(
        (
            "",
            "ek one एक",
            "do two दो",
            "teen tin three तीन",
            "chaar char four चार",
            "paanch panch five पाँच पांच",
            "chhe six छह",
            "saat seven सात",
            "aath eight आठ",
            "nau nine नौ",
        )
    )
    for word in words.split()
}


_TENS = {
    word: number * 10
    for number, words in enumerate(
        (
            "",
            "das ten दस",
            "bees twenty बीस",
            "tees thirty तीस",
            "chalis forty चालीस",
            "pachaas pachas fifty पचास",
            "saath sixty साठ",
            "sattar seventy सत्तर",
            "assi eighty अस्सी",
            "nabbe ninety नब्बे",
        )
    )
    for word in words.split()
}


_SPOKEN = re.compile(
    r"(?<!\w)("
    + "|".join(_HUNDREDS)
    + r")\s+(?:sau|sao|sou|hundred|सौ)"
    + r"(?:\s+(?:and\s+)?("
    + "|".join(_TENS)
    + r"))?(?!\w)",
    re.I,
)


def spoken_money(text):
    text = text.lower().translate(
        str.maketrans("०१२३४५६७८९", "0123456789")
    )

    text = _SPOKEN.sub(
        lambda m: str(
            100 * _HUNDREDS[m[1]]
            + _TENS.get(m[2], 0)
        ),
        text,
    )

    text = re.sub(
        r"(?<!\w)(?:saadhe|sadhe|साढ़े)\s+([1-9])00(?!\d)",
        r"\g<1>50",
        text,
    )

    text = re.sub(
        r"(?<!\w)"
        r"(?:rupay[ae]?|rupaiye|rupees?|rupe[ye]|"
        r"रुपए|रुपये|रुपया)(?!\w)",
        "rupees",
        text,
    )

    text = re.sub(
        r"(?:बजट|budget)\s*(?:hai|है|mera|का)?"
        r"\s*(?=₹?\s*\d)",
        "budget ",
        text,
    )

    return re.sub(
        r"(₹?\s*\d+(?:\.\d+)?)\s*(?:rupees\s*)?"
        r"(?:ke\s+andar|ke\s+under|se\s+kam|tak|"
        r"के अंदर|तक|से कम)(?!\w)",
        r" under \1 ",
        text,
    )