"""Pure ASGI bearer authentication & exact `/mcp` dispatcher for Streamable HTTP.

Avoids Starlette's `app.mount('/mcp', ...)` trailing-slash 307 redirect trap AND
avoids `BaseHTTPMiddleware` buffering issues on SSE streams. Both `/mcp` and
`/mcp/` are served directly with strict JWT verification.
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from typing import Any, Callable, Dict, Optional

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.database import get_database
from backend.services.security import (
    AuthenticationError,
    decode_access_token,
    extract_bearer_token,
)

# Per-request authenticated user injected into MCP tool handlers
current_mcp_user: ContextVar[Optional[Dict[str, Any]]] = ContextVar(
    "current_mcp_user", default=None
)


async def resolve_user_from_token(token: str) -> Dict[str, Any]:
    """Verify JWT bearer token and load fresh user profile from MongoDB."""
    payload = decode_access_token(token)
    user_id = payload["sub"]
    db = get_database()
    user = await db.users.find_one({"id": user_id}, {"password_hash": 0})
    if not user or (payload.get("jti") and await db.revocations.find_one({"_id": payload["jti"]})):
        raise AuthenticationError("Session expired. Sign in again.")
    return user


def get_authenticated_mcp_user() -> Dict[str, Any]:
    """Return the authenticated user bound to the active MCP request."""
    user = current_mcp_user.get()
    if not user:
        raise AuthenticationError("MCP request is missing authenticated user context.")
    return user


async def _send_json_401(send: Send, message: str) -> None:
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "error": {"code": -32001, "message": f"Unauthorized: {message}"},
            "id": None,
        }
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"www-authenticate", b"Bearer"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class MCPExactPathAuthMiddleware:
    """Pure ASGI middleware routing exact `/mcp` (and `/mcp/`) straight to FastMCP.

    Eliminates Starlette 307 redirects on `POST /mcp` for MCP Inspector and
    Streamable HTTP clients while enforcing strict JWT bearer auth on every method
    except CORS preflight `OPTIONS`.
    """

    def __init__(self, app: ASGIApp, mcp_app_factory: Callable[[], ASGIApp]) -> None:
        self.app = app
        self._mcp_app = mcp_app_factory()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path not in {"/mcp", "/mcp/"}:
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        try:
            token = extract_bearer_token(headers.get("authorization"))
            user = await resolve_user_from_token(token)
        except AuthenticationError as exc:
            await _send_json_401(send, str(exc))
            return

        # Normalize `/mcp/` to exact `/mcp` so FastMCP matches with zero 307 redirects
        normalized_scope = dict(scope)
        normalized_scope["path"] = "/mcp"
        normalized_scope["raw_path"] = b"/mcp"

        reset_token = current_mcp_user.set(user)
        try:
            await self._mcp_app(normalized_scope, receive, send)
        finally:
            current_mcp_user.reset(reset_token)
