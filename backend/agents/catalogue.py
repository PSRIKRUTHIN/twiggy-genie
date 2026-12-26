"""Use catalogue vocabulary for spelling only. Availability and IDs come from MCP."""
import json
import re
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def vocabulary():
    path = Path(__file__).resolve().parents[2] / "data" / "dishes.json"
    names = {d["name"].casefold() for d in json.loads(path.read_text(encoding="utf8"))}
    bases = {name.split(" (")[0] for name in names}
    # Exact variants and unambiguous suffixes ("chicken biryani") are valid search terms.
    suffixes = {" ".join(n.split()[1:]) for n in bases if len(n.split()) >= 3}
    return sorted(names | bases | suffixes, key=lambda s: (-len(s), s))


def requested_name(text, proposed):
    text = re.sub(r"\b(?:do not|don['’]t) add\b.*?\bcart\b", "", text.casefold())
    if re.search(r"\b(?:replace|remove|instead of|except|avoid|without|not|swap|no)\b", text):
        return proposed
    matches = []
    for name in vocabulary():
        if re.search(r"(?<!\w)" + re.escape(name) + r"s?(?!\w)", text) and not any(name in m for m in matches):
            matches.append(name)
    if len(matches) > 1:
        return None
    if matches:
        return matches[0]
    if not proposed:
        return proposed
    key = proposed.casefold().strip()
    if key in text and key not in vocabulary():
        if any(key in name for name in vocabulary()):
            return proposed
        similar = get_close_matches(key, vocabulary(), n=2, cutoff=.91)
        if len(similar) == 1:
            return similar[0]
        if len(similar) > 1:
            return None
    return proposed


def constrained_meal(state):
    """A standalone constrained meal brief delegates a reversible selection."""
    text = state.get("user_message", "").lower().strip().rstrip(".!")
    words = re.split(r"[\s,\u2010-\u2015₹-]+", text)
    allowed = set(("a an please jain vegetarian veg mild spicy light food meal breakfast lunch dinner supper "
                   "khana without no free under below within gluten dairy soy milk egg eggs peanut peanuts "
                   "tree nut nuts shellfish and inr rs").split())
    if any(word and not word.isdecimal() and word not in allowed for word in words):
        return False
    if state.get("current_cart", {}).get("items"):
        return False
    previous = next((m["content"] for m in reversed(state.get("history_messages", []))
                     if m.get("role") == "user"), "")
    if re.search(r"\b(recommend\w*|show|list|suggest\w*|compare|browse|options|do not|don't)\b", previous, re.I):
        return False
    return bool(re.search(r"\b(meal|food|lunch|dinner|breakfast|supper|khana)\b", text)
                and re.search(r"\b(jain|vegetarian|veg)\b", text)
                and re.search(r"\b(free|without|no|under|below|within|mild|light|spicy)\b", text))
