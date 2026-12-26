"""Domain constants and shared enums for Twiggy Genie."""

from __future__ import annotations

from enum import Enum
from typing import Dict, Tuple


class DietType(str, Enum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(str, Enum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class OrderStatus(str, Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


ORDER_PROGRESSION = [
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
]

# Seconds from placed_at for each simulated order lifecycle transition
ORDER_STAGE_OFFSETS_SECONDS: Dict[OrderStatus, int] = {
    OrderStatus.PLACED: 0,
    OrderStatus.ACCEPTED: 30,
    OrderStatus.PREPARING: 90,
    OrderStatus.OUT_FOR_DELIVERY: 210,
    OrderStatus.DELIVERED: 360,
}

# Known dataset allergens (normalized lowercase)
KNOWN_ALLERGENS = (
    "peanut",
    "tree_nut",
    "gluten",
    "soy",
    "dairy",
    "egg",
    "shellfish",
)

# Representative city center coordinates (lat, lng) for users who have not pinned exact GPS
CITY_DEFAULT_COORDS: Dict[str, Tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

SUPPORTED_CITIES = tuple(CITY_DEFAULT_COORDS.keys())
