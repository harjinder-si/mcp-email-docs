"""Streamable HTTP transport — bearer auth and Origin policy (CF-04–06, E-HTTP-*)."""

from __future__ import annotations

from starlette.testclient import TestClient

from mcp_email_docs.config import Settings, build_transport_security, is_loopback_host
from mcp_email_docs.http_auth import BearerTokenMiddleware
from mcp_email_docs.server import build_http_app

MCP_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


def _http_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "mcp_transport": "http",
        "mcp_host": "127.0.0.1",
        "mcp_port": 8000,
        "mcp_auth_token": "test-secret-token",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_build_transport_security_loopback_defaults() -> None:
    security = build_transport_security(_http_settings(mcp_auth_token=None))
    assert security is not None
    assert security.enable_dns_rebinding_protection is True
    assert "127.0.0.1:*" in security.allowed_hosts
    assert "http://localhost:*" in security.allowed_origins


def test_build_transport_security_non_loopback_without_allowlists() -> None:
    settings = _http_settings(mcp_host="0.0.0.0", mcp_auth_token="secret")
    assert not is_loopback_host(settings.mcp_host)
    assert build_transport_security(settings) is None


def test_build_transport_security_non_loopback_with_origins() -> None:
    settings = _http_settings(
        mcp_host="0.0.0.0",
        mcp_auth_token="secret",
        mcp_allowed_origins=frozenset({"https://app.example"}),
        mcp_allowed_hosts=frozenset({"app.example:*"}),
    )
    security = build_transport_security(settings)
    assert security is not None
    assert security.allowed_origins == ["https://app.example"]
    assert "app.example:*" in security.allowed_hosts


def test_cf04_missing_bearer_returns_401() -> None:
    """E-HTTP-01 / CF-04: missing Authorization → 401 before MCP dispatch."""
    app = build_http_app(_http_settings())
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp", json=MCP_INIT, headers=MCP_HEADERS)
    assert response.status_code == 401
    assert response.headers.get("www-authenticate", "").lower().startswith("bearer")


def test_cf05_wrong_bearer_returns_401() -> None:
    """E-HTTP-01 / CF-05: wrong bearer → 401."""
    app = build_http_app(_http_settings())
    headers = {**MCP_HEADERS, "Authorization": "Bearer wrong-token"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp", json=MCP_INIT, headers=headers)
    assert response.status_code == 401


def test_valid_bearer_reaches_mcp() -> None:
    app = build_http_app(_http_settings())
    headers = {**MCP_HEADERS, "Authorization": "Bearer test-secret-token"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp", json=MCP_INIT, headers=headers)
    assert response.status_code == 200
    assert "email-docs" in response.text or "protocolVersion" in response.text


def test_loopback_without_token_allows_unauthenticated() -> None:
    """CF-03 companion: localhost HTTP without MCP_AUTH_TOKEN skips bearer check."""
    app = build_http_app(_http_settings(mcp_auth_token=None))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp", json=MCP_INIT, headers=MCP_HEADERS)
    assert response.status_code == 200


def test_cf06_disallowed_origin_rejected() -> None:
    """CF-06: disallowed Origin → 403."""
    app = build_http_app(_http_settings())
    headers = {
        **MCP_HEADERS,
        "Authorization": "Bearer test-secret-token",
        "Origin": "https://evil.example",
    }
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp", json=MCP_INIT, headers=headers)
    assert response.status_code == 403
    assert "origin" in response.text.lower()


def test_allowed_origin_accepted() -> None:
    app = build_http_app(_http_settings())
    headers = {
        **MCP_HEADERS,
        "Authorization": "Bearer test-secret-token",
        "Origin": "http://localhost:6274",
    }
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/mcp", json=MCP_INIT, headers=headers)
    assert response.status_code == 200


def test_bearer_middleware_unit_missing_and_wrong() -> None:
    """Direct middleware checks without spinning MCP session manager."""
    calls: list[str] = []

    async def inner(scope, receive, send):  # noqa: ANN001
        calls.append("inner")
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = BearerTokenMiddleware(inner, expected_token="secret")
    # No lifespan on the stub app — avoid TestClient context manager
    client = TestClient(app, raise_server_exceptions=True)
    assert client.get("/").status_code == 401
    assert client.get("/", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/", headers={"Authorization": "Bearer secret"}).status_code == 204
    assert calls == ["inner"]


def test_cli_http_refuses_non_loopback_without_token() -> None:
    """E-HTTP-02: process refuses to start (via load_settings / ConfigError)."""
    import os
    import subprocess
    import sys

    env = os.environ.copy()
    env["MCP_TRANSPORT"] = "http"
    env["MCP_HOST"] = "0.0.0.0"
    env.pop("MCP_AUTH_TOKEN", None)

    result = subprocess.run(
        [sys.executable, "-m", "mcp_email_docs", "serve"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=10,
    )
    assert result.returncode == 1
    assert "MCP_AUTH_TOKEN" in result.stderr
