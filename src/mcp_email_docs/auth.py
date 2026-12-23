"""Google OAuth, token persistence, and API service builders."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from mcp_email_docs.config import Settings, load_settings

logger = logging.getLogger(__name__)

SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/documents",
)

_credentials_lock = threading.RLock()
_cached_credentials: Credentials | None = None
_cached_token_path: Path | None = None


class AuthError(Exception):
    """Authentication or authorization failure (missing token, scopes, refresh)."""


def required_scopes() -> frozenset[str]:
    return frozenset(SCOPES)


def _scopes_sufficient(creds: Credentials) -> bool:
    granted = frozenset(creds.scopes or ())
    return required_scopes().issubset(granted)


def _ensure_parent_dir(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _chmod_private(path: Path) -> None:
    """Best-effort mode 0600 (meaningful on Unix; limited on Windows)."""
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        logger.warning("Could not set permissions on %s: %s", path, exc)


def save_credentials(creds: Credentials, token_path: Path) -> None:
    """Persist credentials to disk with restrictive permissions."""
    _ensure_parent_dir(token_path)
    payload = json.loads(creds.to_json())
    # Ensure scopes are recorded even if the library omits them in some paths
    if not payload.get("scopes"):
        payload["scopes"] = list(SCOPES)

    tmp_path = token_path.with_suffix(token_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _chmod_private(tmp_path)
    tmp_path.replace(token_path)
    _chmod_private(token_path)
    logger.info("Saved Google OAuth token to %s", token_path)


def _decode_token_json(raw: str) -> dict[str, Any]:
    """Accept base64-encoded or raw authorized-user JSON."""
    text = raw.strip()
    if not text.startswith("{"):
        try:
            text = base64.b64decode(text, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise AuthError("GOOGLE_TOKEN_JSON is not valid base64 or JSON.") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AuthError("GOOGLE_TOKEN_JSON does not decode to valid JSON.") from exc
    if not isinstance(payload, dict) or not payload.get("refresh_token"):
        raise AuthError(
            "GOOGLE_TOKEN_JSON must be an authorized-user token with a refresh_token. "
            "Run `python -m mcp_email_docs auth` locally and encode token.json."
        )
    return payload


def _payload_scopes(payload: dict[str, Any]) -> frozenset[str]:
    raw = payload.get("scopes") or ()
    if isinstance(raw, str):
        raw = raw.split()
    return frozenset(raw)


def _file_has_required_scopes(token_path: Path) -> bool:
    try:
        payload = json.loads(token_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and required_scopes().issubset(_payload_scopes(payload))


def bootstrap_token_file(settings: Settings) -> bool:
    """Write GOOGLE_TOKEN_JSON to the token file if the file does not exist yet.

    An existing file is kept (it may hold a newer refreshed token) unless it lacks
    required scopes and GOOGLE_TOKEN_JSON grants them, e.g. after a re-auth that
    added a scope. Returns True when a file was written.
    """
    if not settings.google_token_json:
        return False
    token_path = settings.google_token_file
    with _credentials_lock:
        payload = _decode_token_json(settings.google_token_json)
        if token_path.is_file():
            if _file_has_required_scopes(token_path):
                return False
            if not required_scopes().issubset(_payload_scopes(payload)):
                return False
        _ensure_parent_dir(token_path)
        tmp_path = token_path.with_suffix(token_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        _chmod_private(tmp_path)
        tmp_path.replace(token_path)
        _chmod_private(token_path)
    logger.info("Bootstrapped Google OAuth token to %s from GOOGLE_TOKEN_JSON", token_path)
    return True


def load_credentials(token_path: Path) -> Credentials | None:
    """Load credentials from disk, or None if the file is missing.

    Scopes are taken from the token file so we can detect insufficient grants.
    """
    if not token_path.is_file():
        return None
    return Credentials.from_authorized_user_file(str(token_path))



def refresh_credentials(creds: Credentials, token_path: Path | None = None) -> Credentials:
    """Refresh an expired access token; optionally persist the update."""
    if not creds.refresh_token:
        raise AuthError(
            "Stored Google credentials have no refresh token. "
            "Run: python -m mcp_email_docs auth"
        )
    try:
        creds.refresh(Request())
    except RefreshError as exc:
        raise AuthError(
            "Google token refresh failed. Re-authenticate with: "
            "python -m mcp_email_docs auth"
        ) from exc

    if token_path is not None:
        save_credentials(creds, token_path)
    return creds


def run_oauth_flow(settings: Settings | None = None) -> Credentials:
    """Interactive desktop OAuth; writes token.json and returns credentials."""
    settings = settings or load_settings()
    secret_path = settings.google_client_secret_file
    if not secret_path.is_file():
        raise AuthError(
            f"OAuth client secrets not found at {secret_path}. "
            "Download a Desktop app client JSON from Google Cloud Console "
            "and set GOOGLE_CLIENT_SECRET_FILE."
        )

    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(secret_path), list(SCOPES))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise AuthError(
            f"Could not read OAuth client secrets at {secret_path}: {exc}"
        ) from exc

    logger.info("Opening browser for Google OAuth consent…")
    try:
        creds = flow.run_local_server(port=0, prompt="consent")
    except Exception as exc:  # noqa: BLE001 — surface as AuthError for CLI
        raise AuthError(f"OAuth consent flow failed: {exc}") from exc

    if not _scopes_sufficient(creds):
        raise AuthError(
            "Granted scopes are missing required permissions "
            f"(need {', '.join(SCOPES)}). Re-run auth and approve all scopes."
        )

    save_credentials(creds, settings.google_token_file)
    _set_cached(creds, settings.google_token_file)
    return creds


def get_credentials(settings: Settings | None = None) -> Credentials:
    """Return valid credentials, refreshing if needed. Never opens a browser."""
    global _cached_credentials, _cached_token_path

    settings = settings or load_settings()
    token_path = settings.google_token_file

    with _credentials_lock:
        if (
            _cached_credentials is not None
            and _cached_token_path == token_path
            and _cached_credentials.valid
            and _scopes_sufficient(_cached_credentials)
        ):
            return _cached_credentials

        bootstrap_token_file(settings)
        creds = load_credentials(token_path)
        if creds is None:
            raise AuthError(
                f"No Google token at {token_path}. "
                "Run: python -m mcp_email_docs auth"
            )

        if not _scopes_sufficient(creds):
            raise AuthError(
                "Stored token is missing required scopes "
                f"(need {', '.join(SCOPES)}). "
                "Run: python -m mcp_email_docs auth"
            )

        needs_refresh = (not creds.token) or creds.expired
        if needs_refresh:
            if creds.refresh_token:
                creds = refresh_credentials(creds, token_path)
            else:
                raise AuthError(
                    "Stored Google credentials are invalid or expired. "
                    "Run: python -m mcp_email_docs auth"
                )
        elif not creds.valid:
            raise AuthError(
                "Stored Google credentials are invalid. "
                "Run: python -m mcp_email_docs auth"
            )

        _set_cached(creds, token_path)
        return creds


def build_service(
    service_name: str,
    version: str,
    *,
    settings: Settings | None = None,
) -> Any:
    """Build an authorized Google API discovery client."""
    creds = get_credentials(settings)
    return build(service_name, version, credentials=creds, cache_discovery=False)


def clear_credentials_cache() -> None:
    """Drop the process-wide credentials cache (tests / re-auth)."""
    global _cached_credentials, _cached_token_path
    with _credentials_lock:
        _cached_credentials = None
        _cached_token_path = None


def _set_cached(creds: Credentials, token_path: Path) -> None:
    global _cached_credentials, _cached_token_path
    _cached_credentials = creds
    _cached_token_path = token_path


def run_auth_cli(settings: Settings | None = None) -> int:
    """CLI entry for `auth`. Returns process exit code."""
    from mcp_email_docs.logging_setup import setup_logging

    setup_logging()
    try:
        settings = settings or load_settings()
        run_oauth_flow(settings)
    except AuthError as exc:
        logger.error("%s", exc)
        return 1
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected auth failure: %s", exc)
        return 1

    print(
        f"Authentication successful. Token saved to {settings.google_token_file}",
        flush=True,
    )
    return 0
