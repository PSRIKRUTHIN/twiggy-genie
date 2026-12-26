"""FastAPI entrypoint serving REST routes and the exact `/mcp` Streamable HTTP server."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.database import close_mongo_connection, connect_to_mongo
from backend.mcp_server.auth import MCPExactPathAuthMiddleware
from backend.mcp_server.server import get_mcp_streamable_http_app
from backend.routes import agent, auth, commerce, evals, groups

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("twiggy_genie")


@asynccontextmanager
async def lifespan(app: FastAPI):
    del app
    settings = get_settings()
    if settings.mongodb_uri:
        await connect_to_mongo()
    else:
        logger.warning(
            "MONGODB_URI not set — database routes will fail until configured."
        )
    try:
        from backend.mcp_server.server import mcp_server

        async with mcp_server.session_manager.run():
            yield
    except AttributeError:
        yield
    finally:
        await close_mongo_connection()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Twiggy Genie API & MCP Server",
        description=(
            "AI-powered food ordering backend powered by FastAPI, MongoDB Atlas "
            "(async PyMongo), LangGraph, Groq API, and an official remote MCP server "
            "over Streamable HTTP at exact /mcp."
        ),
        version="1.0.0",
        lifespan=lifespan,
    )

    # Pure ASGI auth + exact `/mcp` dispatcher added before CORSMiddleware so
    # CORSMiddleware wraps it (outermost) and adds CORS headers to /mcp responses
    # and OPTIONS preflights with zero 307 trailing-slash redirects.
    app.add_middleware(
        MCPExactPathAuthMiddleware,
        mcp_app_factory=get_mcp_streamable_http_app,
    )

    # Restricted CORS — never use wildcard "*" with authenticated endpoints
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "X-Twiggy-Session",
            "X-Twiggy-User",
            "Content-Type",
            "Accept",
            "Mcp-Session-Id",
            "MCP-Protocol-Version",
            "Last-Event-ID",
        ],
        expose_headers=["Mcp-Session-Id"],
    )

    @app.get("/health", tags=["system"])
    async def health() -> dict:
        return {
            "status": "ok",
            "service": "twiggy-genie-backend",
            "mcp_endpoint": "/mcp",
            "mcp_transport": "streamable_http",
            "llm_provider": "groq",
            "llm_model": settings.groq_model,
            "simulated_orders": True,
        }

    # Mount REST API routers
    app.include_router(auth.router)
    app.include_router(commerce.router)
    app.include_router(agent.router)
    app.include_router(groups.router)
    app.include_router(evals.router)

    return app


app = create_app()
