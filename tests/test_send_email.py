"""send_email tool — dry-run and mocked Gmail send."""

from __future__ import annotations

import base64
import json
from email import message_from_bytes
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_email_docs.config import Settings
from mcp_email_docs.gmail_tool import build_mime_message, mime_to_gmail_raw, send_email
from mcp_email_docs.validation import ValidationError, parse_send_email_input


def _settings(**kwargs: object) -> Settings:
    defaults: dict[str, object] = {
        "dry_run": False,
        "allowed_recipient_domains": frozenset(),
        "google_token_file": Path("token.json"),
    }
    defaults.update(kwargs)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_build_mime_plain_and_headers() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com", "b@example.com"],
            "subject": "Subj",
            "body": "Hello world",
            "cc": ["c@example.com"],
            "bcc": ["d@example.com"],
            "reply_to": "reply@example.com",
        }
    )
    msg = build_mime_message(payload)
    assert msg["To"] == "a@example.com, b@example.com"
    assert msg["Cc"] == "c@example.com"
    assert msg["Bcc"] == "d@example.com"
    assert msg["Reply-To"] == "reply@example.com"
    assert msg["Subject"] == "Subj"
    assert msg.get_content_type() == "text/plain"
    assert "Hello world" in msg.get_content()


def test_build_mime_html() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "Subj",
            "body": "<b>Hi</b>",
            "is_html": True,
        }
    )
    msg = build_mime_message(payload)
    assert msg.get_content_type() == "text/html"


def test_mime_to_gmail_raw_roundtrip() -> None:
    payload = parse_send_email_input(
        {"to": ["a@example.com"], "subject": "S", "body": "B"}
    )
    raw = mime_to_gmail_raw(build_mime_message(payload))
    decoded = base64.urlsafe_b64decode(raw.encode("ascii"))
    parsed = message_from_bytes(decoded)
    assert parsed["Subject"] == "S"
    assert parsed["To"] == "a@example.com"


def test_dry_run_no_api_call() -> None:
    mock_service = MagicMock()
    result = send_email(
        {"to": ["a@example.com"], "subject": "Dry", "body": "ping"},
        settings=_settings(dry_run=True),
        gmail_service=mock_service,
    )
    assert result["status"] == "dry_run"
    assert result["message_id"] is None
    assert result["to"] == ["a@example.com"]
    mock_service.users.assert_not_called()


def test_dry_run_still_validates() -> None:
    with pytest.raises(ValidationError):
        send_email(
            {"to": ["bad"], "subject": "Dry", "body": "ping"},
            settings=_settings(dry_run=True),
            gmail_service=MagicMock(),
        )


def test_mocked_send_success() -> None:
    mock_service = MagicMock()
    mock_service.users.return_value.messages.return_value.send.return_value.execute.return_value = {
        "id": "msg-123",
        "threadId": "thr-456",
    }

    result = send_email(
        {"to": ["a@example.com"], "subject": "Live", "body": "ping"},
        settings=_settings(dry_run=False),
        gmail_service=mock_service,
    )

    assert result == {
        "status": "sent",
        "message_id": "msg-123",
        "thread_id": "thr-456",
    }
    send_call = mock_service.users.return_value.messages.return_value.send
    send_call.assert_called_once()
    kwargs = send_call.call_args.kwargs
    assert kwargs["userId"] == "me"
    assert "raw" in kwargs["body"]


def test_allowlist_enforced_before_send() -> None:
    mock_service = MagicMock()
    with pytest.raises(ValidationError, match="ALLOWED_RECIPIENT_DOMAINS"):
        send_email(
            {"to": ["outsider@evil.com"], "subject": "X", "body": "y"},
            settings=_settings(
                dry_run=False,
                allowed_recipient_domains=frozenset({"example.com"}),
            ),
            gmail_service=mock_service,
        )
    mock_service.users.assert_not_called()


def test_gmail_http_error_mapped() -> None:
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    from mcp_email_docs.errors import ErrorKind, ToolError

    mock_service = MagicMock()
    resp = Response({"status": "403"})
    mock_service.users.return_value.messages.return_value.send.return_value.execute.side_effect = HttpError(
        resp, b'{"error":{"message":"forbidden"}}'
    )

    with pytest.raises(ToolError, match="permission denied") as caught:
        send_email(
            {"to": ["a@example.com"], "subject": "X", "body": "y"},
            settings=_settings(dry_run=False),
            gmail_service=mock_service,
        )
    assert caught.value.kind == ErrorKind.PERMISSION_DENIED


def test_tool_registered() -> None:
    from mcp_email_docs.server import mcp

    tools = getattr(mcp, "_tool_manager").list_tools()
    names = {t.name for t in tools}
    assert "send_email" in names


def test_send_email_tool_dry_run_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_email_docs.server import send_email_tool

    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.delenv("ALLOWED_RECIPIENT_DOMAINS", raising=False)

    with patch("mcp_email_docs.gmail_tool.build_service") as mock_build:
        raw = send_email_tool(
            to=["a@example.com"],
            subject="Tool dry",
            body="hello",
        )
        mock_build.assert_not_called()

    data = json.loads(raw)
    assert data["status"] == "dry_run"


def test_se_a10_missing_message_id_is_upstream() -> None:
    from mcp_email_docs.errors import ErrorKind, ToolError

    mock_service = MagicMock()
    mock_service.users.return_value.messages.return_value.send.return_value.execute.return_value = {
        "threadId": "thr-only",
    }
    with pytest.raises(ToolError) as caught:
        send_email(
            {"to": ["a@example.com"], "subject": "X", "body": "y"},
            settings=_settings(dry_run=False),
            gmail_service=mock_service,
        )
    assert caught.value.kind == ErrorKind.UPSTREAM


def test_header_injection_not_in_mime() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "Hello\r\nBcc: evil@x.com",
            "body": "body",
        }
    )
    msg = build_mime_message(payload)
    subject = msg["Subject"] or ""
    # CR/LF stripped so a second header cannot be injected into the MIME envelope
    assert "\r" not in subject and "\n" not in subject
    assert subject == "HelloBcc: evil@x.com"
    assert msg.get("Bcc") is None


def test_elog01_dry_run_info_omits_body_and_addresses(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    caplog.set_level(logging.INFO)
    send_email(
        {
            "to": ["secret.user@example.com"],
            "subject": "Confidential subject line",
            "body": "TOP SECRET BODY CONTENT DO NOT LOG",
        },
        settings=_settings(dry_run=True),
        gmail_service=MagicMock(),
    )
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "secret.user@example.com" not in joined
    assert "TOP SECRET BODY CONTENT DO NOT LOG" not in joined
    assert "DRY_RUN send_email" in joined


def test_tool_validation_error_no_stack_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_email_docs.server import send_email_tool

    monkeypatch.setenv("DRY_RUN", "true")
    with pytest.raises(RuntimeError) as caught:
        send_email_tool(to=["not-an-email"], subject="x", body="y")
    msg = str(caught.value)
    assert "validation_error" in msg
    assert "Traceback" not in msg
    assert "File " not in msg
