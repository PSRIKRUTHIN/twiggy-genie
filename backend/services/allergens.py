"""Canonical catalogue allergens and ingredient mentions in food requests."""
import re

ALIASES = {
    "egg": "egg eggs omelette omelet omelettes",
    "peanut": "peanut peanuts groundnut groundnuts",
    "tree_nut": "tree_nut tree_nuts treenut treenuts nut nuts almond almonds cashew cashews walnut walnuts pistachio pistachios hazelnut hazelnuts",
    "dairy": "dairy milk cheese paneer yogurt yoghurt curd ghee",
    "gluten": "gluten wheat barley rye",
    "soy": "soy soya soybean soybeans tofu",
    "shellfish": "shellfish shellfishes shrimp shrimps prawn prawns crab crabs lobster lobsters mussel mussels oyster oysters",
}
INDEX = {alias: key for key, names in ALIASES.items() for alias in names.split()}
TERM = re.compile(r"\b(?:" + "|".join(a.replace("_", r"[\s_-]+") for a in INDEX) + r")\b")
NEGATIVE = re.compile(r"\b(?:no|without|avoid(?:ing)?|exclude|excluding|allergic to|allergy to|free of|bina|hold the|minus)\s+(?:any |the )?$")
SUFFIX = re.compile(r"[\s-]+(?:free|bina|se allergy|allerg(?:y|ies)|mat dalna|nahi)\b|less\b")


def canonical(value):
    key = re.sub(r"[\s_-]+", "_", str(value).strip().casefold())
    return INDEX.get(key, key)


def normalize(values):
    return {canonical(v) for v in values or () if v}


def mentions(text):
    text = re.sub(r"[\u2010-\u2015]", "-", text.casefold())
    text = re.sub(r"\beggless\b", "egg-free", text)
    included, excluded = set(), set()
    end, negative = 0, False
    for match in TERM.finditer(text):
        gap = text[end:match.start()]
        end = match.end()
        if match[0] == "milk" and re.search(r"\b(soy|soya|oat|almond|coconut|rice|cashew)[ -]$", text[:match.start()]):
            continue
        negative = bool(re.search(r"\bnon[- ]$", gap) or NEGATIVE.search(gap) or SUFFIX.match(text[end:]) or
                        negative and re.fullmatch(r"\s*(?:,\s*|and\s+|or\s+|&\s*)", gap))
        (excluded if negative else included).add(canonical(match[0]))
    return included, excluded


def omit_conflicts(name, avoided):
    """Keep the dish family when searching for a substitute."""
    return " ".join(TERM.sub(lambda m: "" if canonical(m[0]) in avoided else m[0],
                             name.casefold()).strip(" -").split())
