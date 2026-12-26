"""Idempotent MongoDB Atlas seeding script for Twiggy Genie.

Preserves all original dataset IDs:
- Restaurants: R001 .. R120 (120 documents)
- Dishes:      D0001 .. D3000 (3,000 documents)

Usage:
    python -m scripts.seed_database
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, List

from pymongo import UpdateOne

from backend.database import close_mongo_connection, connect_to_mongo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("seed_database")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def load_json_array(filename: str) -> List[Dict[str, Any]]:
    path = DATA_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Required dataset file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path}")
    return data


async def seed() -> None:
    restaurants = load_json_array("restaurants.json")
    dishes = load_json_array("dishes.json")

    db = await connect_to_mongo()
    try:
        # Upsert restaurants preserving original IDs and fields exactly
        rest_ops = []
        for rest in restaurants:
            rest_doc = {
                "id": str(rest["id"]),
                "name": str(rest["name"]),
                "city": str(rest["city"]),
                "cuisine": str(rest["cuisine"]),
                # Stored as raw untrusted text — never passed directly into LLM instructions
                "description": str(rest.get("description", "")),
                "lat": float(rest["lat"]),
                "lng": float(rest["lng"]),
                "rating": float(rest["rating"]),
                "open_hours": str(rest.get("open_hours", "10:00-23:00")),
                "is_open": bool(rest.get("is_open", True)),
                "price_band": int(rest.get("price_band", 2)),
            }
            rest_ops.append(
                UpdateOne({"id": rest_doc["id"]}, {"$set": rest_doc}, upsert=True)
            )
        if rest_ops:
            res = await db.restaurants.bulk_write(rest_ops, ordered=False)
            logger.info(
                "Seeded restaurants: matched=%d upserted=%d modified=%d (source=%d)",
                res.matched_count,
                res.upserted_count,
                res.modified_count,
                len(rest_ops),
            )

        # Upsert dishes preserving original IDs and fields exactly
        dish_ops = []
        for dish in dishes:
            dish_doc = {
                "id": str(dish["id"]),
                "restaurant_id": str(dish["restaurant_id"]),
                "name": str(dish["name"]),
                "veg_type": str(dish["veg_type"]).lower(),
                "jain_friendly": bool(dish.get("jain_friendly", False)),
                "spice_level": int(dish.get("spice_level", 1)),
                "allergens": [str(a).strip().lower() for a in dish.get("allergens", [])],
                "price": float(dish["price"]),
                "prep_minutes": int(dish.get("prep_minutes", 15)),
                "rating": float(dish.get("rating", 4.0)),
            }
            dish_ops.append(
                UpdateOne({"id": dish_doc["id"]}, {"$set": dish_doc}, upsert=True)
            )
        if dish_ops:
            res = await db.dishes.bulk_write(dish_ops, ordered=False)
            logger.info(
                "Seeded dishes: matched=%d upserted=%d modified=%d (source=%d)",
                res.matched_count,
                res.upserted_count,
                res.modified_count,
                len(dish_ops),
            )

        r_count = await db.restaurants.count_documents({})
        d_count = await db.dishes.count_documents({})
        logger.info("Verification counts -> restaurants=%d dishes=%d", r_count, d_count)
    finally:
        await close_mongo_connection()


if __name__ == "__main__":
    asyncio.run(seed())
