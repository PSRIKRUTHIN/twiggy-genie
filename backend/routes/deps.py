"""Shared FastAPI dependencies for JWT authentication & error translation."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, HTTPException, Request, status

from backend.services.browser_session import request_token
from backend.database import get_database
from backend.services.guardrails import GuardrailViolationError
from backend.services.security import (
    AuthenticationError,
    decode_access_token,
)


async def get_current_user(request: Request) -> Dict[str, Any]:
    """Require valid Bearer JWT token and load current user document from MongoDB."""
    try:
        token = request_token(request)
        payload = decode_access_token(token)
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    db = get_database()
    user = await db.users.find_one({"id": payload["sub"]}, {"password_hash": 0})
    if payload.get("jti") and await db.revocations.find_one({"_id": payload["jti"]}):
        user = None
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_bearer_token(request: Request) -> str:
    """Extract raw Bearer JWT token from the Authorization header for MCP HTTP forwarding."""
    try:
        return request_token(request)
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def raise_for_guardrail(exc: GuardrailViolationError) -> None:
    """Map deterministic guardrail codes to accurate HTTP status codes."""
    status_map = {
        "FORBIDDEN_CROSS_USER_ACCESS": status.HTTP_403_FORBIDDEN,
        "OWNER_ONLY_ACTION": status.HTTP_403_FORBIDDEN,
        "RESTAURANT_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "DISH_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "ORDER_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "GROUP_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "CONFIRMATION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "DUPLICATE_ORDER": status.HTTP_409_CONFLICT,
        "CHECKOUT_CONFLICT": status.HTTP_409_CONFLICT,
        "CART_MODIFIED": status.HTTP_409_CONFLICT,
        "GROUP_FINALIZE_CONFLICT": status.HTTP_409_CONFLICT,
        "CONFIRMATION_ALREADY_USED": status.HTTP_409_CONFLICT,
        "CONFIRMATION_RACE_CONFLICT": status.HTTP_409_CONFLICT,
        "HIGH_VALUE_CONFIRMATION_INVALIDATED": status.HTTP_409_CONFLICT,
        "RESTAURANT_CONFLICT": status.HTTP_409_CONFLICT,
        "ALREADY_CANCELLED": status.HTTP_409_CONFLICT,
        "HIGH_VALUE_CONFIRMATION_REQUIRED": status.HTTP_428_PRECONDITION_REQUIRED,
    }
    code = status_map.get(exc.code, status.HTTP_400_BAD_REQUEST)
    raise HTTPException(
        status_code=code,
        detail={"code": exc.code, "message": exc.message, "details": exc.details},
    ) from exc
