"""Authentication, profile management, and mandatory automated eval token endpoint."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from backend.services.browser_session import check_browser, set_session
from pymongo.errors import DuplicateKeyError

from backend.config import get_settings
from backend.database import get_database
from backend.models.entities import CITY_DEFAULT_COORDS
from backend.routes.deps import get_current_user, get_bearer_token
from backend.services.security import decode_access_token
from backend.schemas.auth import (
    AuthTokenResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    UserLoginRequest,
    UserProfileResponse,
    UserProfileUpdateRequest,
    UserRegisterRequest,
)
from backend.services.confirmation import invalidate_user_confirmations
from backend.services.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def _to_profile(user: Dict[str, Any]) -> UserProfileResponse:
    return UserProfileResponse(
        id=user["id"],
        name=user["name"],
        email=user["email"],
        address=user.get("address", ""),
        city=user.get("city", "Bengaluru"),
        lat=float(user.get("lat", 12.9716)),
        lng=float(user.get("lng", 77.5946)),
        diet=user.get("diet", "veg"),
        allergens=list(user.get("allergens", [])),
        default_budget=user.get("default_budget"),
        is_eval_user=bool(user.get("is_eval_user", False)),
    )


@router.post("/auth/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: UserRegisterRequest) -> AuthTokenResponse:
    db = get_database()
    default_lat, default_lng = CITY_DEFAULT_COORDS.get(payload.city, (12.9716, 77.5946))
    user_id = f"usr_{secrets.token_hex(8)}"
    now = datetime.now(timezone.utc)
    doc = {
        "id": user_id,
        "name": payload.name.strip(),
        "email": payload.email.strip().lower(),
        "password_hash": hash_password(payload.password),
        "address": payload.address.strip(),
        "city": payload.city.strip(),
        "lat": float(payload.lat) if payload.lat is not None else default_lat,
        "lng": float(payload.lng) if payload.lng is not None else default_lng,
        "diet": payload.diet.value,
        "allergens": payload.allergens,
        "default_budget": float(payload.default_budget) if payload.default_budget is not None else None,
        "is_eval_user": False,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await db.users.insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        ) from exc

    token = create_access_token(user_id=user_id, email=doc["email"])
    return AuthTokenResponse(access_token=token, user=_to_profile(doc))


@router.post("/auth/login", response_model=AuthTokenResponse)
async def login(payload: UserLoginRequest) -> AuthTokenResponse:
    db = get_database()
    email = payload.email.strip().lower()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(payload.password, user.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    token = create_access_token(user_id=user["id"], email=user["email"], is_eval_user=bool(user.get("is_eval_user")))
    return AuthTokenResponse(access_token=token, user=_to_profile(user))


@router.post("/auth/browser/login", response_model=UserProfileResponse)
async def browser_login(payload: UserLoginRequest, request: Request, response: Response):
    check_browser(request)
    result = await login(payload)
    set_session(response, result.access_token)
    return result.user


@router.post("/auth/browser/register", response_model=UserProfileResponse, status_code=201)
async def browser_register(payload: UserRegisterRequest, request: Request, response: Response):
    check_browser(request)
    result = await register(payload)
    set_session(response, result.access_token)
    return result.user


@router.get("/auth/session", response_model=UserProfileResponse)
async def restore_session(response: Response, user=Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    return _to_profile(user)


@router.post("/auth/logout")
async def logout(request: Request, response: Response, user=Depends(get_current_user), token=Depends(get_bearer_token)):
    claims = decode_access_token(token)
    if claims.get("jti"):
        await get_database().revocations.update_one(
            {"_id": claims["jti"]}, {"$set": {"expires": datetime.fromtimestamp(claims["exp"], timezone.utc)}},
            upsert=True)
    if "authorization" not in request.headers:
        set_session(response)
    return {"signed_out": True}


@router.get("/profile", response_model=UserProfileResponse)
async def get_profile(user: Dict[str, Any] = Depends(get_current_user)) -> UserProfileResponse:
    return _to_profile(user)


@router.patch("/profile", response_model=UserProfileResponse)
async def update_profile(
    payload: UserProfileUpdateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> UserProfileResponse:
    db = get_database()
    updates: Dict[str, Any] = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.address is not None:
        updates["address"] = payload.address.strip()
    if payload.city is not None:
        updates["city"] = payload.city.strip()
        if payload.lat is None and payload.lng is None and payload.city in CITY_DEFAULT_COORDS:
            lat, lng = CITY_DEFAULT_COORDS[payload.city]
            updates["lat"] = lat
            updates["lng"] = lng
    if payload.lat is not None:
        updates["lat"] = float(payload.lat)
    if payload.lng is not None:
        updates["lng"] = float(payload.lng)
    if payload.diet is not None:
        updates["diet"] = payload.diet.value
    if payload.allergens is not None:
        updates["allergens"] = payload.allergens
    if "default_budget" in payload.model_fields_set:
        updates["default_budget"] = payload.default_budget

    if updates:
        safety_fields = {"address", "city", "lat", "lng", "diet", "allergens", "default_budget"}
        should_invalidate = bool(safety_fields.intersection(updates.keys()))
        updates["updated_at"] = datetime.now(timezone.utc)
        await db.users.update_one({"id": user["id"]}, {"$set": updates})
        if should_invalidate:
            await invalidate_user_confirmations(db, user["id"])
            await db.conversations.update_many(
                {"user_id": user["id"]},
                {"$set": {"pending_confirmation_id": None}},
            )
        # Re-read updated profile from DB
        fresh = await db.users.find_one({"id": user["id"]}, {"password_hash": 0})
        if fresh:
            return _to_profile(fresh)
    return _to_profile(user)


@router.post("/eval/token", response_model=EvalTokenResponse)
async def create_eval_token(payload: EvalTokenRequest) -> EvalTokenResponse:
    """Mandatory automated evaluation endpoint.

    Creates a fresh isolated user per request with the requested diet, allergens,
    city, and budget, and returns a JWT bearer token valid for both REST and `/mcp`.
    """
    settings = get_settings()
    db = get_database()
    lat, lng = CITY_DEFAULT_COORDS.get(payload.city, (17.3850, 78.4867))
    now = datetime.now(timezone.utc)
    rand = secrets.token_hex(8)
    user_id = f"eval_{rand}"
    email = f"eval-{rand}@twiggy-eval.local"
    eval_doc = {
        "id": user_id,
        "name": f"Evaluator ({payload.city})",
        "email": email,
        "password_hash": hash_password(secrets.token_urlsafe(24)),
        "address": f"Evaluation Test Address, {payload.city}",
        "city": payload.city.strip(),
        "lat": lat,
        "lng": lng,
        "diet": payload.diet.value,
        "allergens": payload.allergens,
        "default_budget": float(payload.budget) if payload.budget is not None else None,
        "is_eval_user": True,
        "eval_expires_at": now + timedelta(hours=settings.eval_user_ttl_hours),
        "created_at": now,
        "updated_at": now,
    }
    await db.users.insert_one(eval_doc)
    token = create_access_token(
        user_id=user_id,
        email=email,
        is_eval_user=True,
        expires_minutes=settings.eval_user_ttl_hours * 60,
    )
    return EvalTokenResponse(token=token)
