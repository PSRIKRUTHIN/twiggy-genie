"""Browser-only session transport. External MCP always requires a bearer."""
from fastapi import HTTPException, Request, Response

from backend.config import get_settings
from backend.services.security import decode_access_token, extract_bearer_token, AuthenticationError


def cookie_name():
    return "__Host-twiggy" if get_settings()._is_production else "twiggy_local"


def check_browser(request: Request):
    settings = get_settings()
    origin = request.headers.get("origin")
    local_read = (not origin and request.method in {"GET", "HEAD"}
                  and request.headers.get("sec-fetch-site") == "same-origin")
    allowed = origin in settings.allowed_origins
    if not settings._is_production and request.url.hostname in ("localhost", "127.0.0.1"):
        allowed |= origin == str(request.base_url).rstrip("/")
    if request.headers.get("x-twiggy-session") != "browser" or not (allowed or local_read):
        raise HTTPException(403, "Untrusted browser request.")


def request_token(request: Request):
    if "authorization" in request.headers:
        return extract_bearer_token(request.headers.get("authorization"))
    token = request.cookies.get(cookie_name())
    if not token:
        raise AuthenticationError("Sign in to continue.")
    check_browser(request)
    expected = request.headers.get("x-twiggy-user")
    if expected and expected != decode_access_token(token)["sub"]:
        raise AuthenticationError("Session changed. Reload to continue.")
    return token


def set_session(response: Response, token: str = ""):
    settings = get_settings()
    secure = settings._is_production
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(cookie_name(), token, path="/", httponly=True, secure=secure,
                        samesite="none" if secure else "lax",
                        max_age=settings.access_token_expire_minutes * 60 if token else 0)
    # Python 3.12 SimpleCookie lacks Partitioned. Delete from the same partition.
    if secure:
        response.headers["set-cookie"] += "; Partitioned"
