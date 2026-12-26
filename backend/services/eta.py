"""Haversine distance and delivery ETA calculation utilities.

Assumptions (documented in README.md and ARCHITECTURE.md):
- Mean Earth radius: 6,371.0 km
- Urban delivery speed: configurable via DELIVERY_SPEED_KMH (default 24.0 km/h)
- Courier dispatch & handoff buffer: DELIVERY_PICKUP_BUFFER_MINUTES (default 5 min)
- ETA formula: prep_minutes + ceil((distance_km / speed_kmh) * 60) + buffer_minutes
"""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers between two GPS coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return round(EARTH_RADIUS_KM * c, 2)


def calculate_eta_minutes(
    prep_minutes: int,
    distance_km: float,
    speed_kmh: float = 24.0,
    pickup_buffer_minutes: int = 5,
) -> int:
    """Compute realistic total delivery ETA in whole minutes."""
    safe_speed = max(5.0, float(speed_kmh))
    safe_distance = max(0.0, float(distance_km))
    safe_prep = max(1, int(prep_minutes))
    travel_minutes = math.ceil((safe_distance / safe_speed) * 60.0)
    return int(safe_prep + travel_minutes + max(0, int(pickup_buffer_minutes)))


def calculate_delivery_fee(distance_km: float, subtotal: float) -> float:
    """Simple transparent delivery fee calculation in INR."""
    if subtotal <= 0:
        return 0.0
    if subtotal >= 799.0:
        return 0.0
    base = 25.0
    per_km = 5.0
    return round(min(75.0, base + max(0.0, distance_km - 1.0) * per_km), 2)


def calculate_taxes(subtotal: float) -> float:
    """5% simulated GST on food subtotal."""
    if subtotal <= 0:
        return 0.0
    from decimal import Decimal, ROUND_HALF_UP
    return float((Decimal(str(subtotal)) * Decimal("0.05")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
