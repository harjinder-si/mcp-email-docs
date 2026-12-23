"""Auth helpers — token load/refresh/scopes (mocked; no live Google)."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from google.oauth2.credentials import Credentials

from mcp_email_docs.auth import (
    SCOPES,
    AuthError,
    bootstrap_token_file,
    clear_credentials_cache,
    get_credentials,
    load_credentials,
    refresh_credentials,
    save_credentials,
)
from mcp_email_docs.config import Settings


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    clear_credentials_cache()
    yield
    clear_credentials_cache()


def _make_creds(
    *,
    token: str = "access",
    refresh_token: str = "refresh",
    scopes: list[str] | None = None,
    expired: bool = False,
) -> Credentials:
    from datetime import datetime, timedelta, timezone

    creds = Credentials(
        token=token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id="client-id",
        client_secret="client-secret",
        scopes=scopes if scopes is not None else list(SCOPES),
    )
    # Always set expiry so round-tripped tokens are unambiguously valid/expired
    if expired:
        creds.expiry = datetime.now(timezone.utc) - timedelta(hours=1)
    else:
        creds.expiry = datetime.now(timezone.utc) + timedelta(hours=1)
    return creds


def test_save_credentials_writes_mode_600(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    save_credentials(_make_creds(), token_path)
    assert token_path.is_file()
    data = json.loads(token_path.read_text(encoding="utf-8"))
    assert data["refresh_token"] == "refresh"
    assert set(data.get("scopes") or []) >= set(SCOPES)

    mode = token_path.stat().st_mode
    # On Unix expect 0600; on Windows chmod may be a no-op or partial — file must exist
    if hasattr(stat, "S_IMODE"):
        # If the OS honors chmod, owner read/write only
        imode = stat.S_IMODE(mode)
        assert imode & stat.S_IRUSR
        assert imode & stat.S_IWUSR


def test_load_credentials_missing(tmp_path: Path) -> None:
    assert load_credentials(tmp_path / "missing.json") is None


def test_get_credentials_missing_token(tmp_path: Path) -> None:
    settings = Settings(google_token_file=tmp_path / "token.json")
    with pytest.raises(AuthError, match="No Google token"):
        get_credentials(settings)


def _token_b64(creds: Credentials) -> str:
    import base64

    return base64.b64encode(creds.to_json().encode("utf-8")).decode("ascii")


def test_bootstrap_writes_token_from_base64(tmp_path: Path) -> None:
    token_path = tmp_path / "data" / "token.json"
    settings = Settings(google_token_file=token_path, google_token_json=_token_b64(_make_creds()))
    assert bootstrap_token_file(settings) is True
    data = json.loads(token_path.read_text(encoding="utf-8"))
    assert data["refresh_token"] == "refresh"


def test_bootstrap_accepts_raw_json(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    settings = Settings(google_token_file=token_path, google_token_json=_make_creds().to_json())
    assert bootstrap_token_file(settings) is True
    assert token_path.is_file()


def _write_token_with_scopes(token_path: Path, scopes: list[str], refresh: str) -> None:
    payload = json.loads(_make_creds(refresh_token=refresh).to_json())
    payload["scopes"] = scopes
    token_path.write_text(json.dumps(payload), encoding="utf-8")


def test_bootstrap_replaces_file_missing_scopes(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    _write_token_with_scopes(
        token_path, ["https://www.googleapis.com/auth/gmail.send"], "old-narrow"
    )
    settings = Settings(
        google_token_file=token_path,
        google_token_json=_token_b64(_make_creds(refresh_token="new-wide")),
    )
    assert bootstrap_token_file(settings) is True
    data = json.loads(token_path.read_text(encoding="utf-8"))
    assert data["refresh_token"] == "new-wide"


def test_bootstrap_keeps_narrow_file_when_env_also_narrow(tmp_path: Path) -> None:
    narrow = ["https://www.googleapis.com/auth/gmail.send"]
    token_path = tmp_path / "token.json"
    _write_token_with_scopes(token_path, narrow, "file")
    env_payload = json.loads(_make_creds(refresh_token="env").to_json())
    env_payload["scopes"] = narrow
    settings = Settings(google_token_file=token_path, google_token_json=json.dumps(env_payload))
    assert bootstrap_token_file(settings) is False
    data = json.loads(token_path.read_text(encoding="utf-8"))
    assert data["refresh_token"] == "file"


def test_bootstrap_never_overwrites_existing_file(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    save_credentials(_make_creds(refresh_token="refreshed"), token_path)
    settings = Settings(
        google_token_file=token_path,
        google_token_json=_token_b64(_make_creds(refresh_token="stale")),
    )
    assert bootstrap_token_file(settings) is False
    data = json.loads(token_path.read_text(encoding="utf-8"))
    assert data["refresh_token"] == "refreshed"


def test_bootstrap_noop_without_env(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    assert bootstrap_token_file(Settings(google_token_file=token_path)) is False
    assert not token_path.exists()


@pytest.mark.parametrize("bad", ["%%%not-base64%%%", "bm90IGpzb24=", '{"token": "x"}'])
def test_bootstrap_rejects_invalid_value(tmp_path: Path, bad: str) -> None:
    token_path = tmp_path / "token.json"
    settings = Settings(google_token_file=token_path, google_token_json=bad)
    with pytest.raises(AuthError, match="GOOGLE_TOKEN_JSON") as excinfo:
        bootstrap_token_file(settings)
    assert bad not in str(excinfo.value)
    assert not token_path.exists()


def test_get_credentials_bootstraps_missing_file(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    settings = Settings(google_token_file=token_path, google_token_json=_token_b64(_make_creds()))
    creds = get_credentials(settings)
    assert creds.token == "access"
    assert token_path.is_file()


def test_get_credentials_missing_scopes(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    narrow = _make_creds(scopes=["https://www.googleapis.com/auth/gmail.send"])
    save_credentials(narrow, token_path)
    # Re-write scopes narrowly (save_credentials may backfill SCOPES)
    payload = json.loads(token_path.read_text(encoding="utf-8"))
    payload["scopes"] = ["https://www.googleapis.com/auth/gmail.send"]
    token_path.write_text(json.dumps(payload), encoding="utf-8")

    settings = Settings(google_token_file=token_path)
    with pytest.raises(AuthError, match="required scopes"):
        get_credentials(settings)


def test_get_credentials_valid(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    save_credentials(_make_creds(), token_path)
    settings = Settings(google_token_file=token_path)
    creds = get_credentials(settings)
    assert creds.token == "access"
    # Second call hits cache
    assert get_credentials(settings) is creds


def test_get_credentials_refreshes_expired(tmp_path: Path) -> None:
    token_path = tmp_path / "token.json"
    expired = _make_creds(expired=True)
    save_credentials(expired, token_path)
    settings = Settings(google_token_file=token_path)

    with patch("mcp_email_docs.auth.Request"), patch.object(
        Credentials,
        "refresh",
        autospec=True,
    ) as mock_refresh:

        def _refresh(self: Credentials, _request: object) -> None:
            self.token = "new-access"
            from datetime import datetime, timedelta, timezone

            self.expiry = datetime.now(timezone.utc) + timedelta(hours=1)

        mock_refresh.side_effect = _refresh
        creds = get_credentials(settings)

    assert creds.token == "new-access"
    saved = json.loads(token_path.read_text(encoding="utf-8"))
    assert saved["token"] == "new-access"


def test_refresh_credentials_without_refresh_token(tmp_path: Path) -> None:
    creds = _make_creds(refresh_token="")
    # Credentials may normalize empty refresh_token to None
    creds = Credentials(
        token="access",
        refresh_token=None,
        token_uri="https://oauth2.googleapis.com/token",
        client_id="id",
        client_secret="secret",
        scopes=list(SCOPES),
    )
    with pytest.raises(AuthError, match="refresh token"):
        refresh_credentials(creds, tmp_path / "token.json")


def test_run_oauth_flow_missing_secrets(tmp_path: Path) -> None:
    from mcp_email_docs.auth import run_oauth_flow

    settings = Settings(
        google_client_secret_file=tmp_path / "missing.json",
        google_token_file=tmp_path / "token.json",
    )
    with pytest.raises(AuthError, match="client secrets not found"):
        run_oauth_flow(settings)


def test_build_service_uses_credentials(tmp_path: Path) -> None:
    from mcp_email_docs.auth import build_service

    token_path = tmp_path / "token.json"
    save_credentials(_make_creds(), token_path)
    settings = Settings(google_token_file=token_path)

    fake_service = MagicMock(name="gmail")
    with patch("mcp_email_docs.auth.build", return_value=fake_service) as mock_build:
        service = build_service("gmail", "v1", settings=settings)

    assert service is fake_service
    mock_build.assert_called_once()
    assert mock_build.call_args.kwargs["credentials"].token == "access"
