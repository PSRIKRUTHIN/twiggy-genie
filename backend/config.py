"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings with zero hardcoded API keys or credentials."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Twiggy Genie"
    app_env: str = "development"
    debug: bool = False

    @field_validator("debug", mode="before")
    @classmethod
    def parse_debug(cls, value):
        # Some Windows shells set DEBUG to a log level.
        return False if str(value).upper() in {"WARN", "WARNING", "INFO", "ERROR"} else value

    # Groq API (runtime LLM + Whisper STT)
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_whisper_model: str = "whisper-large-v3-turbo"
    groq_timeout_seconds: float = 30.0
    groq_max_retries: int = 2
    # Optional explicit pricing overrides (USD per 1M tokens). 0.0 uses model table below.
    groq_input_cost_per_1m: float = 0.0
    groq_output_cost_per_1m: float = 0.0

    # MongoDB Atlas (async PyMongo)
    mongodb_uri: str = ""
    mongodb_db_name: str = "twiggy_genie"

    # Authentication (JWT)
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    # CORS, Hostnames & URLs
    frontend_url: str = "http://localhost:5173"
    additional_allowed_origins: str = "http://localhost:3000"
    mcp_server_url: str = "http://localhost:8000/mcp"
    render_external_hostname: str = ""
    additional_allowed_hosts: str = ""

    # Guardrails & Commerce Constants
    confirmation_ttl_seconds: int = 300
    high_value_threshold_inr: float = 2000.0
    delivery_speed_kmh: float = 24.0
    delivery_pickup_buffer_minutes: int = 5
    max_agent_tool_loops: int = 6
    max_item_quantity: int = 25
    eval_user_ttl_hours: int = 24

    @property
    def _is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def allowed_origins(self) -> List[str]:
        def _is_localhost(origin: str) -> bool:
            lower = origin.lower()
            return (
                lower.startswith("http://localhost")
                or lower.startswith("https://localhost")
                or lower.startswith("http://127.0.0.1")
                or lower.startswith("https://127.0.0.1")
                or lower.startswith("http://[::1]")
                or lower.startswith("https://[::1]")
            )

        origins: List[str] = []
        primary = self.frontend_url.strip().rstrip("/")
        if primary and not (self._is_production and _is_localhost(primary)):
            origins.append(primary)
        for extra in self.additional_allowed_origins.split(","):
            cleaned = extra.strip().rstrip("/")
            if not cleaned:
                continue
            if self._is_production and _is_localhost(cleaned):
                continue
            if cleaned not in origins:
                origins.append(cleaned)
        return origins

    @property
    def mcp_allowed_hosts(self) -> List[str]:
        """Explicit Host allowlist for FastMCP DNS rebinding protection (prevents HTTP 421 on Render)."""
        from urllib.parse import urlparse

        hosts: List[str] = []
        if not self._is_production:
            hosts.extend(
                [
                    "localhost",
                    "localhost:*",
                    "127.0.0.1",
                    "127.0.0.1:*",
                    "[::1]",
                    "[::1]:*",
                ]
            )

        def _add_host(raw: str) -> None:
            cleaned = raw.strip().rstrip("/")
            if not cleaned:
                return
            if "://" in cleaned:
                parsed = urlparse(cleaned)
                hostname = parsed.hostname or ""
            else:
                hostname = cleaned.split("/")[0].split(":")[0]
            if not hostname:
                return
            if self._is_production and hostname.lower() in {"localhost", "127.0.0.1", "[::1]", "::1"}:
                return
            for candidate in (hostname, f"{hostname}:*"):
                if candidate not in hosts:
                    hosts.append(candidate)

        _add_host(self.mcp_server_url)
        _add_host(self.render_external_hostname)
        for item in self.additional_allowed_hosts.split(","):
            _add_host(item)
        return hosts

    def resolve_jwt_secret(self) -> str:
        """Return configured JWT secret or generate an ephemeral one in non-prod dev."""
        if self.jwt_secret and len(self.jwt_secret) >= 32:
            return self.jwt_secret
        if self.app_env.lower() == "production":
            raise RuntimeError(
                "JWT_SECRET environment variable must be set to at least 32 characters in production."
            )
        # Ephemeral process-local secret when running locally without JWT_SECRET configured
        env_key = "_TWIGGY_DEV_JWT_SECRET"
        if env_key not in os.environ:
            os.environ[env_key] = secrets.token_urlsafe(48)
        return os.environ[env_key]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    if settings._is_production:
        from urllib.parse import urlparse
        for url in (settings.mcp_server_url, settings.frontend_url):
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Configure public HTTPS frontend and MCP URLs for production.")
        if urlparse(settings.mcp_server_url).path != "/mcp":
            raise ValueError("MCP_SERVER_URL must end in /mcp.")
    return settings
