"""Dish-level categories independent of restaurant cuisine."""
import re

PATTERNS = {
    "dessert": r"\b(desserts?|sweets?|cakes?|brownies?|jamun|rasmalai|custard|chikki|ice cream|kheer|halwa|kulfi|pudding|cheesecake|pastry|jalebi|laddoo?|barfi|mousse|sorbet)\b",
    "salad": r"\bsalads?\b",
    "soup": r"\bsoups?\b",
    "drink": r"\b(drinks?|juice|lassi|tea|coffee|shake|smoothie|soda|lemonade)\b",
}


def matches_category(dish, category):
    return not category or bool(re.search(PATTERNS[category], dish["name"], re.I))

