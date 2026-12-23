"""append_to_google_doc — ID/URL parse, dry-run, mocked Docs API."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_email_docs.config import Settings
from mcp_email_docs.docs_tool import append_to_google_doc, build_append_request
from mcp_email_docs.validation import (
    MAX_APPEND_BYTES,
    ValidationError,
    extract_document_id,
    parse_append_doc_input,
)

SAMPLE_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
ALL_TOOLS = {
    "send_email",
    "append_to_google_doc",
    "create_google_doc",
    "replace_google_doc_body",
    "get_google_doc",
    "create_gmail_draft",
}


def _settings(**kwargs: object) -> Settings:
    defaults: dict[str, object] = {
        "dry_run": False,
        "google_token_file": Path("token.json"),
    }
    defaults.update(kwargs)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_extract_raw_id() -> None:
    assert extract_document_id(SAMPLE_ID) == SAMPLE_ID


def test_extract_from_edit_url() -> None:
    url = f"https://docs.google.com/document/d/{SAMPLE_ID}/edit"
    assert extract_document_id(url) == SAMPLE_ID


def test_extract_from_url_with_query_and_hash() -> None:
    url = f"https://docs.google.com/document/d/{SAMPLE_ID}/edit?usp=sharing#heading=h.abc"
    assert extract_document_id(url) == SAMPLE_ID


def test_extract_from_preview_url() -> None:
    url = f"https://docs.google.com/document/d/{SAMPLE_ID}/preview"
    assert extract_document_id(url) == SAMPLE_ID


def test_extract_rejects_empty() -> None:
    with pytest.raises(ValidationError):
        extract_document_id("  ")


def test_extract_rejects_non_docs_url() -> None:
    with pytest.raises(ValidationError):
        extract_document_id("https://example.com/x")


def test_extract_rejects_drive_file_url() -> None:
    with pytest.raises(ValidationError):
        extract_document_id("https://drive.google.com/file/d/abc123/view")


def test_extract_rejects_garbage() -> None:
    with pytest.raises(ValidationError):
        extract_document_id("not a doc!!!")


def test_parse_newline_before_default() -> None:
    payload = parse_append_doc_input({"document": SAMPLE_ID, "text": "hello"})
    assert payload.newline_before is True
    assert payload.text_to_insert() == "\nhello"
    assert payload.document_id == SAMPLE_ID


def test_parse_newline_before_false() -> None:
    payload = parse_append_doc_input(
        {"document": SAMPLE_ID, "text": "hello", "newline_before": False}
    )
    assert payload.text_to_insert() == "hello"


def test_parse_empty_text() -> None:
    with pytest.raises(ValidationError):
        parse_append_doc_input({"document": SAMPLE_ID, "text": "   "})


def test_parse_text_too_large() -> None:
    with pytest.raises(ValidationError, match="maximum size"):
        parse_append_doc_input(
            {"document": SAMPLE_ID, "text": "a" * (MAX_APPEND_BYTES + 1)}
        )


def test_build_append_request_shape() -> None:
    body = build_append_request("\nhello")
    assert body["requests"][0]["insertText"]["text"] == "\nhello"
    assert body["requests"][0]["insertText"]["endOfSegmentLocation"] == {}


def test_dry_run_no_api() -> None:
    mock = MagicMock()
    result = append_to_google_doc(
        {"document": f"https://docs.google.com/document/d/{SAMPLE_ID}/edit", "text": "x"},
        settings=_settings(dry_run=True),
        docs_service=mock,
    )
    assert result["status"] == "dry_run"
    assert result["document_id"] == SAMPLE_ID
    assert result["characters_appended"] == 2  # "\n" + "x"
    assert result["document_url"] == f"https://docs.google.com/document/d/{SAMPLE_ID}/edit"
    mock.documents.assert_not_called()


def test_dry_run_still_validates() -> None:
    with pytest.raises(ValidationError):
        append_to_google_doc(
            {"document": "https://example.com/x", "text": "hi"},
            settings=_settings(dry_run=True),
            docs_service=MagicMock(),
        )


def test_mocked_append_success() -> None:
    mock = MagicMock()
    mock.documents.return_value.batchUpdate.return_value.execute.return_value = {}

    result = append_to_google_doc(
        {"document": SAMPLE_ID, "text": "hello", "newline_before": True},
        settings=_settings(dry_run=False),
        docs_service=mock,
    )

    assert result == {
        "status": "appended",
        "document_id": SAMPLE_ID,
        "characters_appended": 6,
        "document_url": f"https://docs.google.com/document/d/{SAMPLE_ID}/edit",
    }
    call = mock.documents.return_value.batchUpdate
    call.assert_called_once()
    assert call.call_args.kwargs["documentId"] == SAMPLE_ID
    assert (
        call.call_args.kwargs["body"]["requests"][0]["insertText"]["text"] == "\nhello"
    )


def test_docs_404_mapped() -> None:
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    from mcp_email_docs.errors import ErrorKind, ToolError

    mock = MagicMock()
    resp = Response({"status": "404"})
    mock.documents.return_value.batchUpdate.return_value.execute.side_effect = HttpError(
        resp, b'{"error":{"message":"not found"}}'
    )

    with pytest.raises(ToolError, match="not found") as caught:
        append_to_google_doc(
            {"document": SAMPLE_ID, "text": "x"},
            settings=_settings(dry_run=False),
            docs_service=mock,
        )
    assert caught.value.kind == ErrorKind.NOT_FOUND


def test_docs_403_mapped() -> None:
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    from mcp_email_docs.errors import ErrorKind, ToolError

    mock = MagicMock()
    resp = Response({"status": "403"})
    mock.documents.return_value.batchUpdate.return_value.execute.side_effect = HttpError(
        resp, b'{"error":{"message":"forbidden"}}'
    )

    with pytest.raises(ToolError, match="Permission denied") as caught:
        append_to_google_doc(
            {"document": SAMPLE_ID, "text": "x"},
            settings=_settings(dry_run=False),
            docs_service=mock,
        )
    assert caught.value.kind == ErrorKind.PERMISSION_DENIED


def test_both_tools_registered() -> None:
    from mcp_email_docs.server import mcp

    tools = getattr(mcp, "_tool_manager").list_tools()
    names = {t.name for t in tools}
    assert names == ALL_TOOLS


def test_append_tool_dry_run_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_email_docs.server import append_to_google_doc_tool

    monkeypatch.setenv("DRY_RUN", "true")

    with patch("mcp_email_docs.docs_tool.build_service") as mock_build:
        raw = append_to_google_doc_tool(document=SAMPLE_ID, text="hello")
        mock_build.assert_not_called()

    data = json.loads(raw)
    assert data["status"] == "dry_run"
    assert data["document_id"] == SAMPLE_ID


def test_ad_a10_canonical_document_url() -> None:
    from mcp_email_docs.validation import document_edit_url

    url = document_edit_url(SAMPLE_ID)
    assert url == f"https://docs.google.com/document/d/{SAMPLE_ID}/edit"

    result = append_to_google_doc(
        {"document": SAMPLE_ID, "text": "x"},
        settings=_settings(dry_run=True),
        docs_service=MagicMock(),
    )
    assert result["document_url"] == url


def test_discovery_tool_schemas_and_descriptions() -> None:
    """E-DISC-01 / MCP-01: every tool has a description + schema."""
    from mcp_email_docs.server import mcp

    tools = getattr(mcp, "_tool_manager").list_tools()
    assert {t.name for t in tools} == ALL_TOOLS
    for tool in tools:
        assert tool.description and len(tool.description.strip()) > 20
        schema = tool.parameters
        assert isinstance(schema, dict)
        assert schema.get("type") == "object" or "properties" in schema
        props = schema.get("properties") or {}
        assert props, f"{tool.name} missing parameter schema"
        if tool.name == "send_email":
            assert "explicitly" in tool.description.lower() or "confirm" in tool.description.lower()
