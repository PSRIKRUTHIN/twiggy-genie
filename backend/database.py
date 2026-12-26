"""Asynchronous PyMongo connection manager and index bootstrapper."""

from __future__ import annotations

import logging
from typing import Optional

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from backend.config import get_settings

logger = logging.getLogger(__name__)

_client: Optional[AsyncMongoClient] = None
_db: Optional[AsyncDatabase] = None


async def connect_to_mongo() -> AsyncDatabase:
    """Connect to MongoDB Atlas using AsyncMongoClient and ensure required indexes."""
    global _client, _db
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError(
            "MONGODB_URI is not configured. Set MONGODB_URI in your environment or .env file."
        )
    if _client is None:
        _client = AsyncMongoClient(
            settings.mongodb_uri,
            tz_aware=True,
            serverSelectionTimeoutMS=8000,
            uuidRepresentation="standard",
        )
        _db = _client[settings.mongodb_db_name]
        await _client.admin.command("ping")
        await ensure_indexes(_db)
        logger.info("Connected to MongoDB database '%s'", settings.mongodb_db_name)
    assert _db is not None
    return _db


async def close_mongo_connection() -> None:
    """Close MongoDB client cleanly on shutdown."""
    global _client, _db
    if _client is not None:
        await _client.close()
        _client = None
        _db = None
        logger.info("Closed MongoDB connection")


def get_database() -> AsyncDatabase:
    """Return the active AsyncDatabase instance."""
    if _db is None:
        raise RuntimeError("Database connection has not been initialized.")
    return _db


def get_client() -> AsyncMongoClient:
    """Return the active AsyncMongoClient for transaction sessions."""
    if _client is None:
        raise RuntimeError("MongoDB client has not been initialized.")
    return _client


async def ensure_indexes(db: AsyncDatabase) -> None:
    """Create unique, query, and TTL indexes across all collections."""
    # Users
    await db.revocations.create_index("expires", expireAfterSeconds=0)
    await db.users.create_index([("email", ASCENDING)], unique=True, name="uniq_user_email")
    await db.users.create_index([("id", ASCENDING)], unique=True, name="uniq_user_id")
    await db.users.create_index(
        [("eval_expires_at", ASCENDING)],
        expireAfterSeconds=0,
        sparse=True,
        name="ttl_eval_users",
    )

    # Restaurants (preserve R001..R120 IDs)
    await db.restaurants.create_index([("id", ASCENDING)], unique=True, name="uniq_restaurant_id")
    await db.restaurants.create_index(
        [("city", ASCENDING), ("is_open", ASCENDING), ("cuisine", ASCENDING)],
        name="idx_restaurant_city_open_cuisine",
    )
    await db.restaurants.create_index([("rating", DESCENDING)], name="idx_restaurant_rating")
    await db.restaurants.create_index(
        [("name", "text"), ("cuisine", "text")],
        name="idx_restaurant_text",
    )

    # Dishes (preserve D0001..D3000 IDs)
    await db.dishes.create_index([("id", ASCENDING)], unique=True, name="uniq_dish_id")
    await db.dishes.create_index(
        [("restaurant_id", ASCENDING), ("veg_type", ASCENDING), ("price", ASCENDING)],
        name="idx_dish_rest_veg_price",
    )
    await db.dishes.create_index(
        [("jain_friendly", ASCENDING), ("spice_level", ASCENDING)],
        name="idx_dish_jain_spice",
    )
    await db.dishes.create_index([("allergens", ASCENDING)], name="idx_dish_allergens")
    await db.dishes.create_index([("name", "text")], name="idx_dish_text")

    # Carts (strictly 1 cart per user)
    await db.carts.create_index([("user_id", ASCENDING)], unique=True, name="uniq_cart_user_id")

    # Orders (strict per-user isolation + duplicate prevention via confirmation_id)
    await db.orders.create_index([("id", ASCENDING)], unique=True, name="uniq_order_id")
    await db.orders.create_index(
        [("user_id", ASCENDING), ("placed_at", DESCENDING)],
        name="idx_orders_user_placed",
    )
    await db.orders.create_index(
        [("confirmation_id", ASCENDING)],
        unique=True,
        sparse=True,
        name="uniq_order_confirmation_id",
    )

    # Confirmations (TTL auto-expiration + atomic single-use lookup)
    await db.confirmations.create_index(
        [("confirmation_id", ASCENDING)],
        unique=True,
        name="uniq_confirmation_id",
    )
    await db.confirmations.create_index(
        [("user_id", ASCENDING), ("used", ASCENDING)],
        name="idx_confirmation_user_used",
    )
    await db.confirmations.create_index(
        [("expires_at", ASCENDING)],
        expireAfterSeconds=0,
        name="ttl_confirmations",
    )

    # Conversations (per-user multi-turn memory)
    await db.conversations.create_index([("id", ASCENDING)], unique=True, name="uniq_conversation_id")
    await db.conversations.create_index(
        [("user_id", ASCENDING), ("updated_at", DESCENDING)],
        name="idx_conversations_user_updated",
    )

    # Group Orders
    await db.group_orders.create_index([("id", ASCENDING)], unique=True, name="uniq_group_order_id")
    await db.group_orders.create_index(
        [("share_code", ASCENDING)],
        unique=True,
        name="uniq_group_share_code",
    )
    await db.group_orders.create_index([("owner_id", ASCENDING)], name="idx_group_owner")
