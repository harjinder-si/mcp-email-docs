"""Phase 1 smoke checks — package import, CLI help, logging to stderr."""

from __future__ import annotations

import logging
import os
import subprocess
import sys


def test_package_version() -> None:
    from mcp_email_docs import __version__

    assert __version__ == "1.0.0"


def test_create_server() -> None:
    from mcp_email_docs.server import create_server, mcp

    assert create_server() is mcp
    assert mcp.name == "email-docs"


def test_setup_logging_uses_stderr(capsys) -> None:
    from mcp_email_docs.logging_setup import setup_logging

    setup_logging(level=logging.INFO)
    logging.getLogger("mcp_email_docs.test").info("phase1-log-probe")
    captured = capsys.readouterr()
    assert "phase1-log-probe" in captured.err
    assert "phase1-log-probe" not in captured.out


def test_logging_redacts_secrets(capsys) -> None:
    from mcp_email_docs.logging_setup import setup_logging

    setup_logging(level=logging.INFO)
    logging.getLogger("mcp_email_docs.test").info(
        "Authorization: Bearer super-secret-token refresh_token=abc123"
    )
    captured = capsys.readouterr()
    assert "super-secret-token" not in captured.err
    assert "abc123" not in captured.err
    assert "[REDACTED]" in captured.err


def test_logging_redacts_google_token_json(capsys) -> None:
    from mcp_email_docs.logging_setup import setup_logging

    setup_logging(level=logging.INFO)
    logging.getLogger("mcp_email_docs.test").info("GOOGLE_TOKEN_JSON=eyJyZWZyZXNoIjoieCJ9")
    captured = capsys.readouterr()
    assert "eyJyZWZyZXNoIjoieCJ9" not in captured.err
    assert "[REDACTED]" in captured.err


def test_cli_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "mcp_email_docs", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "serve" in result.stdout
    assert "auth" in result.stdout


def test_cli_auth_missing_secrets() -> None:
    """Without credentials.json, auth exits non-zero with a clear error."""
    env = os.environ.copy()
    env["GOOGLE_CLIENT_SECRET_FILE"] = "__nonexistent_credentials__.json"
    result = subprocess.run(
        [sys.executable, "-m", "mcp_email_docs", "auth"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode == 1
    assert "not found" in result.stderr.lower()
