"""Environment-based settings for mcp-email-docs."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(Exception):
    """Invalid or unsafe configuration."""


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_domains(raw: str | None) -> frozenset[str]:
    if not raw or not raw.strip():
        return frozenset()
    return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


def _parse_csv(raw: str | None) -> frozenset[str]:
    """Comma-separated values preserving case (hosts / origins)."""
    if not raw or not raw.strip():
        return frozenset()
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def is_loopback_host(host: str) -> bool:
    return host.strip().lower() in LOOPBACK_HOSTS


# FastMCP-compatible DNS-rebinding defaults for loopback HTTP
DEFAULT_LOOPBACK_HOSTS: tuple[str, ...] = ("127.0.0.1:*", "localhost:*", "[::1]:*")
DEFAULT_LOOPBACK_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:*",
    "http://localhost:*",
    "http://[::1]:*",
)


@dataclass(frozen=True)
class Settings:
    google_client_secret_file: Path = Path("./credentials.json")
    google_token_file: Path = Path("./token.json")
    google_token_json: str | None = field(default=None, repr=False)
    mcp_transport: str = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8000
    mcp_auth_token: str | None = None
    mcp_allowed_hosts: frozenset[str] = field(default_factory=frozenset)
    mcp_allowed_origins: frozenset[str] = field(default_factory=frozenset)
    allowed_recipient_domains: frozenset[str] = field(default_factory=frozenset)
    dry_run: bool = False

    @property
    def is_http(self) -> bool:
        return self.mcp_transport == "http"


def validate_settings(settings: Settings) -> None:
    """Fail fast on invalid transport or unsafe HTTP bind."""
    if settings.mcp_transport not in {"stdio", "http"}:
        raise ConfigError(
            f"Invalid MCP_TRANSPORT={settings.mcp_transport!r}; "
            "expected 'stdio' or 'http'."
        )

    if not settings.is_http:
        return

    if settings.mcp_port < 1 or settings.mcp_port > 65535:
        raise ConfigError(f"Invalid MCP_PORT={settings.mcp_port}; expected 1–65535.")

    token = (settings.mcp_auth_token or "").strip()
    if not is_loopback_host(settings.mcp_host) and not token:
        raise ConfigError(
            f"MCP_AUTH_TOKEN is required when MCP_HOST={settings.mcp_host!r} "
            "is not a loopback address. Bind to 127.0.0.1 or set a bearer token."
        )


def load_settings(*, dotenv: bool = True) -> Settings:
    """Load settings from the environment (and optional `.env`)."""
    if dotenv:
        load_dotenv()

    # MCP_PORT wins; PORT is the platform-injected fallback (e.g. Railway)
    port_var = "MCP_PORT"
    port_raw = (os.getenv("MCP_PORT") or "").strip()
    if not port_raw:
        port_var = "PORT"
        port_raw = (os.getenv("PORT") or "").strip() or "8000"
    try:
        port = int(port_raw)
    except ValueError as exc:
        raise ConfigError(f"Invalid {port_var}={port_raw!r}; expected an integer.") from exc

    token = os.getenv("MCP_AUTH_TOKEN")
    if token is not None and not token.strip():
        token = None

    token_json = (os.getenv("GOOGLE_TOKEN_JSON") or "").strip() or None

    settings = Settings(
        google_client_secret_file=Path(
            os.getenv("GOOGLE_CLIENT_SECRET_FILE", "./credentials.json")
        ),
        google_token_file=Path(os.getenv("GOOGLE_TOKEN_FILE", "./token.json")),
        google_token_json=token_json,
        mcp_transport=os.getenv("MCP_TRANSPORT", "stdio").strip().lower() or "stdio",
        mcp_host=os.getenv("MCP_HOST", "127.0.0.1").strip() or "127.0.0.1",
        mcp_port=port,
        mcp_auth_token=token,
        mcp_allowed_hosts=_parse_csv(os.getenv("MCP_ALLOWED_HOSTS")),
        mcp_allowed_origins=_parse_csv(os.getenv("MCP_ALLOWED_ORIGINS")),
        allowed_recipient_domains=_parse_domains(os.getenv("ALLOWED_RECIPIENT_DOMAINS")),
        dry_run=_env_bool("DRY_RUN", False),
    )
    validate_settings(settings)
    return settings


def build_transport_security(settings: Settings):
    """Build FastMCP Host/Origin DNS-rebinding settings for HTTP mode.

    Loopback binds get safe defaults. Non-loopback enables protection only when
    ``MCP_ALLOWED_HOSTS`` and/or ``MCP_ALLOWED_ORIGINS`` are set (Host header for
    ``0.0.0.0`` is not predictable otherwise).
    """
    from mcp.server.transport_security import TransportSecuritySettings

    custom_hosts = sorted(settings.mcp_allowed_hosts)
    custom_origins = sorted(settings.mcp_allowed_origins)

    if is_loopback_host(settings.mcp_host):
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=custom_hosts or list(DEFAULT_LOOPBACK_HOSTS),
            allowed_origins=custom_origins or list(DEFAULT_LOOPBACK_ORIGINS),
        )

    if not custom_hosts and not custom_origins:
        return None

    hosts = custom_hosts or [f"{settings.mcp_host}:*", settings.mcp_host]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=custom_origins,
    )
