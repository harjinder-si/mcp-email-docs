"""Config loading and HTTP safety rules (CF-01–03)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_email_docs.config import ConfigError, Settings, load_settings, validate_settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_TRANSPORT", raising=False)
    monkeypatch.delenv("MCP_HOST", raising=False)
    monkeypatch.delenv("MCP_PORT", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("GOOGLE_TOKEN_JSON", raising=False)
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.delenv("ALLOWED_RECIPIENT_DOMAINS", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET_FILE", raising=False)
    monkeypatch.delenv("GOOGLE_TOKEN_FILE", raising=False)

    settings = load_settings(dotenv=False)
    assert settings.mcp_transport == "stdio"
    assert settings.mcp_host == "127.0.0.1"
    assert settings.mcp_port == 8000
    assert settings.mcp_auth_token is None
    assert settings.dry_run is False
    assert settings.allowed_recipient_domains == frozenset()
    assert settings.google_token_json is None


def test_port_falls_back_to_platform_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_PORT", raising=False)
    monkeypatch.setenv("PORT", "1234")
    assert load_settings(dotenv=False).mcp_port == 1234


def test_mcp_port_wins_over_platform_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_PORT", "9001")
    monkeypatch.setenv("PORT", "1234")
    assert load_settings(dotenv=False).mcp_port == 9001


def test_invalid_platform_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_PORT", raising=False)
    monkeypatch.setenv("PORT", "abc")
    with pytest.raises(ConfigError, match="PORT"):
        load_settings(dotenv=False)


def test_google_token_json_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_TOKEN_JSON", "c2VjcmV0")
    settings = load_settings(dotenv=False)
    assert settings.google_token_json == "c2VjcmV0"
    assert "c2VjcmV0" not in repr(settings)


def test_cf01_invalid_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TRANSPORT", "websocket")
    with pytest.raises(ConfigError, match="MCP_TRANSPORT"):
        load_settings(dotenv=False)


def test_cf02_non_loopback_http_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    with pytest.raises(ConfigError, match="MCP_AUTH_TOKEN"):
        load_settings(dotenv=False)


def test_cf03_loopback_http_without_token_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HOST", "127.0.0.1")
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    settings = load_settings(dotenv=False)
    assert settings.is_http
    assert settings.mcp_auth_token is None


def test_non_loopback_http_with_token_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_AUTH_TOKEN", "secret-token")
    settings = load_settings(dotenv=False)
    assert settings.mcp_auth_token == "secret-token"


def test_allowed_domains_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_RECIPIENT_DOMAINS", "Example.COM, my.org")
    settings = load_settings(dotenv=False)
    assert settings.allowed_recipient_domains == frozenset({"example.com", "my.org"})


def test_dry_run_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRY_RUN", "true")
    assert load_settings(dotenv=False).dry_run is True


def test_invalid_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PORT", "not-a-port")
    with pytest.raises(ConfigError, match="MCP_PORT"):
        load_settings(dotenv=False)


def test_validate_settings_port_range() -> None:
    with pytest.raises(ConfigError, match="MCP_PORT"):
        validate_settings(
            Settings(mcp_transport="http", mcp_host="127.0.0.1", mcp_port=0)
        )


def test_allowed_hosts_and_origins_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "app.example:*, app.example")
    monkeypatch.setenv(
        "MCP_ALLOWED_ORIGINS", "https://app.example, http://localhost:*"
    )
    settings = load_settings(dotenv=False)
    assert settings.mcp_allowed_hosts == frozenset({"app.example:*", "app.example"})
    assert settings.mcp_allowed_origins == frozenset(
        {"https://app.example", "http://localhost:*"}
    )


def test_cf09_env_overrides_dotenv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Process env wins over values from a .env file."""
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("DRY_RUN=false\nMCP_PORT=8000\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("MCP_PORT", "9001")
    settings = load_settings(dotenv=True)
    assert settings.dry_run is True
    assert settings.mcp_port == 9001
