"""create_google_doc / replace_google_doc_body / get_google_doc / create_gmail_draft."""

from __future__ import annotations

import base64
import json
from email import message_from_bytes
from email import policy as email_policy
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_email_docs.config import Settings
from mcp_email_docs.docs_tool import (
    body_end_index,
    build_replace_request,
    create_google_doc,
    document_plain_text,
    get_google_doc,
    replace_google_doc_body,
)
from mcp_email_docs.gmail_tool import create_gmail_draft
from mcp_email_docs.validation import MAX_BODY_BYTES, ValidationError

SAMPLE_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
BODY = "Groww weekly pulse\n\nLine two\n"


def _settings(**kwargs: object) -> Settings:
    defaults: dict[str, object] = {
        "dry_run": False,
        "allowed_recipient_domains": frozenset(),
        "google_token_file": Path("token.json"),
    }
    defaults.update(kwargs)
    return Settings(**defaults)  # type: ignore[arg-type]


def _doc(text: str, title: str = "T") -> dict:
    """Minimal Docs API document whose body holds `text` plus Docs' final newline."""
    full = text + "\n"
    return {
        "title": title,
        "body": {
            "content": [
                {"endIndex": 1, "sectionBreak": {}},
                {
                    "startIndex": 1,
                    "endIndex": 1 + len(full),
                    "paragraph": {"elements": [{"textRun": {"content": full}}]},
                },
            ]
        },
    }


# --- create_google_doc ---


def test_create_doc_calls_create_then_insert() -> None:
    mock = MagicMock()
    docs = mock.documents.return_value
    docs.create.return_value.execute.return_value = {"documentId": SAMPLE_ID}
    docs.batchUpdate.return_value.execute.return_value = {}

    result = create_google_doc(
        {"title": "Pulse — 2026-W52", "body": BODY},
        settings=_settings(),
        docs_service=mock,
    )

    assert result == {
        "status": "created",
        "document_id": SAMPLE_ID,
        "document_url": f"https://docs.google.com/document/d/{SAMPLE_ID}/edit",
        "title": "Pulse — 2026-W52",
        "characters_written": len(BODY),
    }
    assert docs.create.call_args.kwargs["body"] == {"title": "Pulse — 2026-W52"}
    req = docs.batchUpdate.call_args.kwargs["body"]["requests"]
    assert req == [{"insertText": {"text": BODY, "location": {"index": 1}}}]


def test_create_doc_dry_run_no_api() -> None:
    mock = MagicMock()
    result = create_google_doc(
        {"title": "T", "body": BODY}, settings=_settings(dry_run=True), docs_service=mock
    )
    assert result["status"] == "dry_run"
    assert result["document_id"] is None
    mock.documents.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        {"title": " ", "body": "x"},
        {"title": "T", "body": "  "},
        {"title": "T", "body": "a" * (MAX_BODY_BYTES + 1)},
        {"title": "T", "body": "x", "extra": 1},
    ],
)
def test_create_doc_validation(args: dict) -> None:
    with pytest.raises(ValidationError):
        create_google_doc(args, settings=_settings(dry_run=True), docs_service=MagicMock())


def test_create_doc_missing_id_is_upstream_error() -> None:
    from mcp_email_docs.errors import ErrorKind, ToolError

    mock = MagicMock()
    mock.documents.return_value.create.return_value.execute.return_value = {}
    with pytest.raises(ToolError) as caught:
        create_google_doc({"title": "T", "body": "x"}, settings=_settings(), docs_service=mock)
    assert caught.value.kind == ErrorKind.UPSTREAM


# --- replace_google_doc_body ---


def test_build_replace_request_deletes_then_inserts() -> None:
    body = build_replace_request("new", body_end_index=20)
    assert body["requests"] == [
        {"deleteContentRange": {"range": {"startIndex": 1, "endIndex": 19}}},
        {"insertText": {"text": "new", "location": {"index": 1}}},
    ]


def test_build_replace_request_empty_doc_skips_delete() -> None:
    body = build_replace_request("new", body_end_index=2)
    assert body["requests"] == [{"insertText": {"text": "new", "location": {"index": 1}}}]


def test_replace_body_uses_current_end_index() -> None:
    mock = MagicMock()
    docs = mock.documents.return_value
    old = _doc("old body text")
    docs.get.return_value.execute.return_value = old
    docs.batchUpdate.return_value.execute.return_value = {}

    result = replace_google_doc_body(
        {"document": f"https://docs.google.com/document/d/{SAMPLE_ID}/edit", "body": BODY},
        settings=_settings(),
        docs_service=mock,
    )

    assert result["status"] == "replaced"
    assert result["document_id"] == SAMPLE_ID
    assert docs.get.call_args.kwargs["documentId"] == SAMPLE_ID
    reqs = docs.batchUpdate.call_args.kwargs["body"]["requests"]
    end = body_end_index(old)
    assert reqs[0]["deleteContentRange"]["range"] == {"startIndex": 1, "endIndex": end - 1}
    assert reqs[1]["insertText"]["text"] == BODY


def test_replace_body_404_mapped() -> None:
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    from mcp_email_docs.errors import ErrorKind, ToolError

    mock = MagicMock()
    mock.documents.return_value.get.return_value.execute.side_effect = HttpError(
        Response({"status": "404"}), b"{}"
    )
    with pytest.raises(ToolError) as caught:
        replace_google_doc_body(
            {"document": SAMPLE_ID, "body": "x"}, settings=_settings(), docs_service=mock
        )
    assert caught.value.kind == ErrorKind.NOT_FOUND
    mock.documents.return_value.batchUpdate.assert_not_called()


def test_replace_body_rejects_bad_document() -> None:
    with pytest.raises(ValidationError):
        replace_google_doc_body(
            {"document": "https://example.com/x", "body": "x"},
            settings=_settings(dry_run=True),
            docs_service=MagicMock(),
        )


# --- get_google_doc ---


def test_document_plain_text_strips_final_newline() -> None:
    assert document_plain_text(_doc(BODY)) == BODY


def test_document_plain_text_joins_runs_and_paragraphs() -> None:
    doc = {
        "body": {
            "content": [
                {"sectionBreak": {}},
                {"paragraph": {"elements": [{"textRun": {"content": "a"}}, {"textRun": {"content": "b\n"}}]}},
                {"paragraph": {"elements": [{"textRun": {"content": "c\n"}}]}},
            ]
        }
    }
    assert document_plain_text(doc) == "ab\nc"


def test_get_doc_returns_title_and_body() -> None:
    mock = MagicMock()
    mock.documents.return_value.get.return_value.execute.return_value = _doc(BODY, "Pulse")
    result = get_google_doc(SAMPLE_ID, settings=_settings(), docs_service=mock)
    assert result["title"] == "Pulse"
    assert result["body"] == BODY
    assert result["document_url"].endswith(f"/d/{SAMPLE_ID}/edit")


# --- create_gmail_draft ---


def _draft_mock(response: dict | None = None) -> MagicMock:
    mock = MagicMock()
    drafts = mock.users.return_value.drafts.return_value
    drafts.create.return_value.execute.return_value = response or {
        "id": "r-123",
        "message": {"id": "m-456"},
    }
    return mock


def test_create_draft_uses_drafts_create_never_send() -> None:
    mock = _draft_mock()
    result = create_gmail_draft(
        {"to": ["a@example.com"], "subject": "Groww weekly pulse — 2026-W52", "body": BODY},
        settings=_settings(),
        gmail_service=mock,
    )

    assert result == {"status": "drafted", "draft_id": "r-123", "message_id": "m-456"}
    users = mock.users.return_value
    users.messages.return_value.send.assert_not_called()
    users.drafts.return_value.send.assert_not_called()

    call = users.drafts.return_value.create.call_args.kwargs
    assert call["userId"] == "me"
    raw = call["body"]["message"]["raw"]
    msg = message_from_bytes(base64.urlsafe_b64decode(raw), policy=email_policy.default)
    assert msg["To"] == "a@example.com"
    assert msg["Subject"] == "Groww weekly pulse — 2026-W52"
    assert msg.get_content_type() == "text/plain"
    assert msg.get_content().replace("\r\n", "\n") == BODY


def test_create_draft_dry_run_no_api() -> None:
    mock = MagicMock()
    result = create_gmail_draft(
        {"to": ["a@example.com"], "subject": "S", "body": "B"},
        settings=_settings(dry_run=True),
        gmail_service=mock,
    )
    assert result["status"] == "dry_run"
    assert result["draft_id"] is None
    mock.users.assert_not_called()


def test_create_draft_allowlist_enforced() -> None:
    with pytest.raises(ValidationError, match="ALLOWED_RECIPIENT_DOMAINS"):
        create_gmail_draft(
            {"to": ["a@evil.com"], "subject": "S", "body": "B"},
            settings=_settings(allowed_recipient_domains=frozenset({"example.com"})),
            gmail_service=_draft_mock(),
        )


@pytest.mark.parametrize(
    "args",
    [
        {"to": [], "subject": "S", "body": "B"},
        {"to": ["not-an-email"], "subject": "S", "body": "B"},
        {"to": ["a@example.com"], "subject": " ", "body": "B"},
        {"to": ["a@example.com"], "subject": "S", "body": " "},
        {"to": ["a@example.com"], "subject": "S", "body": "B", "bcc": ["b@example.com"]},
    ],
)
def test_create_draft_validation(args: dict) -> None:
    with pytest.raises(ValidationError):
        create_gmail_draft(args, settings=_settings(dry_run=True), gmail_service=MagicMock())


def test_create_draft_subject_header_injection_stripped() -> None:
    mock = _draft_mock()
    create_gmail_draft(
        {"to": ["a@example.com"], "subject": "Hi\r\nBcc: x@evil.com", "body": "B"},
        settings=_settings(),
        gmail_service=mock,
    )
    raw = mock.users.return_value.drafts.return_value.create.call_args.kwargs["body"]["message"]["raw"]
    msg = message_from_bytes(base64.urlsafe_b64decode(raw))
    assert msg["Bcc"] is None
    assert "\n" not in msg["Subject"]


def test_create_draft_missing_id_is_upstream_error() -> None:
    from mcp_email_docs.errors import ErrorKind, ToolError

    with pytest.raises(ToolError) as caught:
        create_gmail_draft(
            {"to": ["a@example.com"], "subject": "S", "body": "B"},
            settings=_settings(),
            gmail_service=_draft_mock({"message": {}}),
        )
    assert caught.value.kind == ErrorKind.UPSTREAM


# --- server wrappers ---


def test_server_tools_dry_run_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_email_docs.server import (
        create_gmail_draft_tool,
        create_google_doc_tool,
        get_google_doc_tool,
        replace_google_doc_body_tool,
    )

    monkeypatch.setenv("DRY_RUN", "true")
    with patch("mcp_email_docs.docs_tool.build_service") as docs_build, patch(
        "mcp_email_docs.gmail_tool.build_service"
    ) as gmail_build:
        created = json.loads(create_google_doc_tool(title="T", body=BODY))
        replaced = json.loads(replace_google_doc_body_tool(document=SAMPLE_ID, body=BODY))
        read = json.loads(get_google_doc_tool(document=SAMPLE_ID))
        drafted = json.loads(
            create_gmail_draft_tool(to=["a@example.com"], subject="S", body=BODY)
        )
        docs_build.assert_not_called()
        gmail_build.assert_not_called()

    assert {created["status"], replaced["status"], read["status"], drafted["status"]} == {
        "dry_run"
    }


def test_draft_tool_has_no_send_parameter() -> None:
    from mcp_email_docs.server import mcp

    tools = {t.name: t for t in getattr(mcp, "_tool_manager").list_tools()}
    props = tools["create_gmail_draft"].parameters.get("properties") or {}
    assert set(props) == {"to", "subject", "body", "cc", "html_body"}
    assert "never sends" in tools["create_gmail_draft"].description.lower()
