"""Password hashing and JWT authentication helpers."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import bcrypt
import jwt

from backend.config import get_settings


class AuthenticationError(Exception):
    """Raised when credentials or bearer tokens are invalid or expired."""


def hash_password(password: str) -> str:
    """Hash plaintext password using bcrypt with per-password random salt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Constant-time password check via bcrypt."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except (ValueError, TypeError):
        return False


def create_access_token(
    user_id: str,
    email: str,
    is_eval_user: bool = False,
    expires_minutes: int | None = None,
) -> str:
    """Issue a signed JWT bearer token bound to a specific user ID."""
    settings = get_settings()
    ttl = expires_minutes or settings.access_token_expire_minutes
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "is_eval": bool(is_eval_user),
        "jti": secrets.token_hex(12),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl)).timestamp()),
    }
    return jwt.encode(
        payload,
        settings.resolve_jwt_secret(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and verify a JWT bearer token."""
    settings = get_settings()
    if not token or not isinstance(token, str):
        raise AuthenticationError("Missing bearer token.")
    try:
        payload = jwt.decode(
            token.strip(),
            settings.resolve_jwt_secret(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid authentication token.") from exc

    user_id = payload.get("sub")
    if not user_id or not isinstance(user_id, str):
        raise AuthenticationError("Token is missing subject identity.")
    return payload


def extract_bearer_token(auth_header: str | None) -> str:
    """Parse an Authorization: Bearer <token> header strictly."""
    if not auth_header:
        raise AuthenticationError("Authorization header is required.")
    parts = auth_header.strip().split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthenticationError("Authorization header must use Bearer scheme.")
    return parts[1].strip()
