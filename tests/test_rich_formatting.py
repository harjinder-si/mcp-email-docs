"""html_body Gmail drafts and Markdown-subset Google Docs writes."""

from __future__ import annotations

import base64
import json
from email import message_from_bytes
from email import policy as email_policy
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_email_docs.config import Settings
from mcp_email_docs.doc_markdown import (
    BULLET_PRESET,
    NUMBERED_PRESET,
    ListRun,
    ParagraphStyle,
    Span,
    build_markdown_requests,
    parse_markdown,
    utf16_len,
)
from mcp_email_docs.docs_tool import (
    create_google_doc,
    get_google_doc,
    replace_google_doc_body,
)
from mcp_email_docs.gmail_tool import build_draft_message, create_gmail_draft
from mcp_email_docs.validation import (
    MAX_BODY_BYTES,
    ValidationError,
    parse_draft_email_input,
)

SAMPLE_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"


def _settings(**kwargs: object) -> Settings:
    defaults: dict[str, object] = {
        "dry_run": False,
        "allowed_recipient_domains": frozenset(),
        "google_token_file": Path("token.json"),
    }
    defaults.update(kwargs)
    return Settings(**defaults)  # type: ignore[arg-type]


def _doc_with_paragraphs(paragraphs: list[str], title: str = "T") -> dict:
    """Docs API document as Docs stores it: one paragraph per line, list glyphs not in text."""
    content: list[dict] = [{"endIndex": 1, "sectionBreak": {}}]
    index = 1
    for text in paragraphs:
        end = index + utf16_len(text) + 1
        content.append(
            {
                "startIndex": index,
                "endIndex": end,
                "paragraph": {"elements": [{"textRun": {"content": text + "\n"}}]},
            }
        )
        index = end
    return {"title": title, "body": {"content": content}}


# --- html_body drafts: MIME structure ---


def _decode_raw(raw: str):
    return message_from_bytes(base64.urlsafe_b64decode(raw), policy=email_policy.default)


def test_draft_without_html_body_is_single_text_plain_part() -> None:
    payload = parse_draft_email_input({"to": ["a@example.com"], "subject": "S", "body": "Hi"})
    msg = build_draft_message(payload)
    assert not msg.is_multipart()
    assert msg.get_content_type() == "text/plain"
    assert msg.get_content().replace("\r\n", "\n") == "Hi\n"


def test_draft_html_none_matches_original_builder_bytes() -> None:
    from email.message import EmailMessage

    payload = parse_draft_email_input(
        {"to": ["a@example.com"], "subject": "S", "body": "Body – ü", "cc": ["c@example.com"]}
    )
    expected = EmailMessage()
    expected["To"] = "a@example.com"
    expected["Subject"] = "S"
    expected["Cc"] = "c@example.com"
    expected.set_content("Body – ü", subtype="plain")
    assert build_draft_message(payload).as_bytes() == expected.as_bytes()


def test_draft_with_html_body_is_multipart_alternative_utf8() -> None:
    plain = "Weekly pulse – W52 · ✓"
    html = "<p><b>Weekly pulse</b> – W52 · ✓</p>"
    payload = parse_draft_email_input(
        {"to": ["a@example.com"], "subject": "S", "body": plain, "html_body": html}
    )
    msg = _decode_raw(base64.urlsafe_b64encode(build_draft_message(payload).as_bytes()).decode())

    assert msg.get_content_type() == "multipart/alternative"
    parts = list(msg.iter_parts())
    assert [p.get_content_type() for p in parts] == ["text/plain", "text/html"]
    assert [p.get_content_charset() for p in parts] == ["utf-8", "utf-8"]
    assert parts[0].get_content().rstrip("\r\n") == plain
    assert parts[1].get_content().rstrip("\r\n") == html
    assert msg["To"] == "a@example.com"


def test_draft_with_html_body_still_only_creates_draft() -> None:
    mock = MagicMock()
    drafts = mock.users.return_value.drafts.return_value
    drafts.create.return_value.execute.return_value = {"id": "r-1", "message": {"id": "m-1"}}

    result = create_gmail_draft(
        {"to": ["a@example.com"], "subject": "S", "body": "B", "html_body": "<p>B</p>"},
        settings=_settings(),
        gmail_service=mock,
    )

    assert result == {"status": "drafted", "draft_id": "r-1", "message_id": "m-1"}
    users = mock.users.return_value
    users.messages.return_value.send.assert_not_called()
    drafts.send.assert_not_called()
    raw = drafts.create.call_args.kwargs["body"]["message"]["raw"]
    assert _decode_raw(raw).get_content_type() == "multipart/alternative"


@pytest.mark.parametrize(
    "html_body",
    ["", "   ", "a" * (MAX_BODY_BYTES + 1)],
    ids=["empty", "blank", "oversized"],
)
def test_draft_html_body_validation(html_body: str) -> None:
    with pytest.raises(ValidationError):
        create_gmail_draft(
            {"to": ["a@example.com"], "subject": "S", "body": "B", "html_body": html_body},
            settings=_settings(dry_run=True),
            gmail_service=MagicMock(),
        )


def test_draft_dry_run_reports_html_size_only_when_set() -> None:
    base = {"to": ["a@example.com"], "subject": "S", "body": "B"}
    plain = create_gmail_draft(base, settings=_settings(dry_run=True))
    html = create_gmail_draft(
        {**base, "html_body": "<p>✓</p>"}, settings=_settings(dry_run=True)
    )
    assert "html_body_bytes" not in plain
    assert html["html_body_bytes"] == len("<p>✓</p>".encode("utf-8"))


# --- markdown parser ---


def test_utf16_len_counts_surrogate_pairs() -> None:
    assert utf16_len("‑–·•") == 4
    assert utf16_len("🚀") == 2


def test_parse_heading_non_ascii_and_multiple_bold_runs() -> None:
    parsed = parse_markdown('# Pulse 🚀 – W52\n**a** · **b** "x * y"\n')

    assert parsed.text == 'Pulse 🚀 – W52\na · b "x * y"\n'
    # "Pulse 🚀 – W52" is 13 code points but 14 UTF-16 units.
    assert parsed.headings == [ParagraphStyle(Span(0, 14), "HEADING_1")]
    assert parsed.bold == [Span(15, 16), Span(19, 20)]
    assert parsed.lists == []


def test_parse_three_bold_runs_and_adjacent_runs() -> None:
    assert parse_markdown("**x** **y**,**z**").bold == [Span(0, 1), Span(2, 3), Span(4, 5)]
    parsed = parse_markdown("**a**b**c**")
    assert parsed.text == "abc"
    assert parsed.bold == [Span(0, 1), Span(2, 3)]


def test_parse_heading_levels() -> None:
    parsed = parse_markdown("# One\n## Two\n### Three")
    assert parsed.text == "One\nTwo\nThree"
    assert parsed.headings == [
        ParagraphStyle(Span(0, 3), "HEADING_1"),
        ParagraphStyle(Span(4, 7), "HEADING_2"),
        ParagraphStyle(Span(8, 13), "HEADING_3"),
    ]


def test_parse_lists_group_consecutive_items_by_kind() -> None:
    parsed = parse_markdown("- one\n• two\n1. three\n2. four\nplain\n- five")
    assert parsed.text == "one\ntwo\nthree\nfour\nplain\nfive"
    assert parsed.lists == [
        ListRun(Span(0, 7), BULLET_PRESET),
        ListRun(Span(8, 18), NUMBERED_PRESET),
        ListRun(Span(25, 29), BULLET_PRESET),
    ]


def test_parse_bold_inside_list_item_and_heading() -> None:
    parsed = parse_markdown("## **Key** ‑ themes\n- **Bold** rest")
    assert parsed.text == "Key ‑ themes\nBold rest"
    assert parsed.headings == [ParagraphStyle(Span(0, 12), "HEADING_2")]
    assert parsed.bold == [Span(0, 3), Span(13, 17)]
    assert parsed.lists == [ListRun(Span(13, 22), BULLET_PRESET)]


@pytest.mark.parametrize(
    "line",
    [
        "---",
        "───────",
        "#### four hashes",
        "#nospace",
        "* star item",
        "2 * 3 = 6",
        "1.5 million",
        "-dash",
        "**unclosed bold",
        "Tail *unmatched** text",
        "****",
        'He said "**" and "*" here',
        "- ",
        "#",
    ],
)
def test_parse_unsupported_or_unmatched_passes_through(line: str) -> None:
    parsed = parse_markdown(line)
    assert parsed.text == line
    assert parsed.headings == [] and parsed.bold == [] and parsed.lists == []


def test_parse_empty_lines_kept_and_offsets_account_for_them() -> None:
    parsed = parse_markdown("\n\n# H\n\n- x\n")
    assert parsed.text == "\n\nH\n\nx\n"
    assert parsed.headings == [ParagraphStyle(Span(2, 3), "HEADING_1")]
    assert parsed.lists == [ListRun(Span(5, 6), BULLET_PRESET)]


def test_parse_empty_line_ends_a_list() -> None:
    parsed = parse_markdown("1. a\n\n1. b")
    assert parsed.lists == [
        ListRun(Span(0, 1), NUMBERED_PRESET),
        ListRun(Span(3, 4), NUMBERED_PRESET),
    ]


def test_parse_normalizes_line_endings() -> None:
    assert parse_markdown("# A\r\nb\rc").text == "A\nb\nc"


# --- markdown → batchUpdate requests ---


def test_build_requests_insert_then_styles_offset_by_index() -> None:
    parsed = parse_markdown("# T\n**b** x\n- i")
    reqs = build_markdown_requests(parsed, index=1)
    assert reqs == [
        {"insertText": {"text": "T\nb x\ni", "location": {"index": 1}}},
        {
            "updateParagraphStyle": {
                "range": {"startIndex": 1, "endIndex": 2},
                "paragraphStyle": {"namedStyleType": "HEADING_1"},
                "fields": "namedStyleType",
            }
        },
        {
            "updateTextStyle": {
                "range": {"startIndex": 3, "endIndex": 4},
                "textStyle": {"bold": True},
                "fields": "bold",
            }
        },
        {
            "createParagraphBullets": {
                "range": {"startIndex": 7, "endIndex": 8},
                "bulletPreset": BULLET_PRESET,
            }
        },
    ]


def test_build_requests_reset_clears_bullets_paragraph_and_text_styles() -> None:
    parsed = parse_markdown("plain 🚀")  # 8 UTF-16 units
    reqs = build_markdown_requests(parsed, index=1, reset_styles=True)
    assert [next(iter(r)) for r in reqs] == [
        "insertText",
        "deleteParagraphBullets",
        "updateParagraphStyle",
        "updateTextStyle",
    ]
    # Paragraph resets also cover the doc's trailing paragraph (old style survives there).
    assert reqs[1]["deleteParagraphBullets"]["range"] == {"startIndex": 1, "endIndex": 10}
    assert reqs[2]["updateParagraphStyle"]["range"] == {"startIndex": 1, "endIndex": 10}
    assert reqs[2]["updateParagraphStyle"]["paragraphStyle"] == {"namedStyleType": "NORMAL_TEXT"}
    assert "indentStart" in reqs[2]["updateParagraphStyle"]["fields"]
    assert reqs[3]["updateTextStyle"] == {
        "range": {"startIndex": 1, "endIndex": 9},
        "textStyle": {},
        "fields": "*",
    }


# --- create / replace in markdown mode ---


MD = "# Pulse – W52\n\nRatings **up**, NPS **flat**.\n- Theme · one\n1. Fix ‑ login\n---"
MD_TEXT = "Pulse – W52\n\nRatings up, NPS flat.\nTheme · one\nFix ‑ login\n---"


def test_create_doc_markdown_single_batch_update() -> None:
    mock = MagicMock()
    docs = mock.documents.return_value
    docs.create.return_value.execute.return_value = {"documentId": SAMPLE_ID}

    result = create_google_doc(
        {"title": "T", "body": MD, "format": "markdown"}, settings=_settings(), docs_service=mock
    )

    assert result["status"] == "created"
    assert result["format"] == "markdown"
    assert result["characters_written"] == len(MD_TEXT)
    docs.batchUpdate.assert_called_once()
    reqs = docs.batchUpdate.call_args.kwargs["body"]["requests"]
    assert reqs[0] == {"insertText": {"text": MD_TEXT, "location": {"index": 1}}}
    kinds = [next(iter(r)) for r in reqs]
    assert "deleteParagraphBullets" not in kinds
    assert kinds.count("createParagraphBullets") == 2


def test_replace_doc_markdown_deletes_resets_then_styles() -> None:
    mock = MagicMock()
    docs = mock.documents.return_value
    docs.get.return_value.execute.return_value = _doc_with_paragraphs(["Old heading", "old"])

    result = replace_google_doc_body(
        {"document": SAMPLE_ID, "body": MD, "format": "markdown"},
        settings=_settings(),
        docs_service=mock,
    )

    assert result["status"] == "replaced"
    assert result["document_id"] == SAMPLE_ID
    assert result["format"] == "markdown"
    docs.create.assert_not_called()
    reqs = docs.batchUpdate.call_args.kwargs["body"]["requests"]
    kinds = [next(iter(r)) for r in reqs]
    assert kinds[:5] == [
        "deleteContentRange",
        "insertText",
        "deleteParagraphBullets",
        "updateParagraphStyle",
        "updateTextStyle",
    ]
    assert reqs[1]["insertText"]["text"] == MD_TEXT


def test_markdown_read_back_equals_stripped_text() -> None:
    parsed = parse_markdown(MD)
    mock = MagicMock()
    mock.documents.return_value.get.return_value.execute.return_value = _doc_with_paragraphs(
        parsed.text.split("\n")
    )
    body = get_google_doc(SAMPLE_ID, settings=_settings(), docs_service=mock)["body"]
    assert body == parsed.text == MD_TEXT


def test_markdown_dry_run_reports_stripped_length() -> None:
    result = create_google_doc(
        {"title": "T", "body": MD, "format": "markdown"}, settings=_settings(dry_run=True)
    )
    assert result["characters_written"] == len(MD_TEXT)
    assert result["format"] == "markdown"


def test_unknown_format_rejected() -> None:
    with pytest.raises(ValidationError):
        create_google_doc(
            {"title": "T", "body": "x", "format": "html"}, settings=_settings(dry_run=True)
        )


# --- plain mode unchanged ---


@pytest.mark.parametrize("extra", [{}, {"format": "plain"}])
def test_plain_create_requests_and_result_unchanged(extra: dict) -> None:
    body = "# not a heading\n- **not bold**\n"
    mock = MagicMock()
    docs = mock.documents.return_value
    docs.create.return_value.execute.return_value = {"documentId": SAMPLE_ID}

    result = create_google_doc(
        {"title": "T", "body": body, **extra}, settings=_settings(), docs_service=mock
    )

    assert result == {
        "status": "created",
        "document_id": SAMPLE_ID,
        "document_url": f"https://docs.google.com/document/d/{SAMPLE_ID}/edit",
        "title": "T",
        "characters_written": len(body),
    }
    assert docs.batchUpdate.call_args.kwargs["body"] == {
        "requests": [{"insertText": {"text": body, "location": {"index": 1}}}]
    }


@pytest.mark.parametrize("extra", [{}, {"format": "plain"}])
def test_plain_replace_requests_and_result_unchanged(extra: dict) -> None:
    body = "## raw **markdown**"
    mock = MagicMock()
    docs = mock.documents.return_value
    docs.get.return_value.execute.return_value = _doc_with_paragraphs(["abc"])  # endIndex 5

    result = replace_google_doc_body(
        {"document": SAMPLE_ID, "body": body, **extra}, settings=_settings(), docs_service=mock
    )

    assert result == {
        "status": "replaced",
        "document_id": SAMPLE_ID,
        "document_url": f"https://docs.google.com/document/d/{SAMPLE_ID}/edit",
        "characters_written": len(body),
    }
    assert docs.batchUpdate.call_args.kwargs["body"] == {
        "requests": [
            {"deleteContentRange": {"range": {"startIndex": 1, "endIndex": 4}}},
            {"insertText": {"text": body, "location": {"index": 1}}},
        ]
    }


# --- server wrappers ---


def test_server_tools_expose_new_optional_params() -> None:
    from mcp_email_docs.server import mcp

    tools = {t.name: t for t in getattr(mcp, "_tool_manager").list_tools()}
    for name in ("create_google_doc", "replace_google_doc_body"):
        props = tools[name].parameters["properties"]
        assert props["format"]["enum"] == ["plain", "markdown"]
        assert props["format"]["default"] == "plain"
        assert "format" not in tools[name].parameters.get("required", [])
    draft = tools["create_gmail_draft"]
    assert "html_body" in draft.parameters["properties"]
    assert "html_body" not in draft.parameters.get("required", [])
    assert "html_body" in draft.description
    assert "Read-back rule" in tools["get_google_doc"].description


def test_server_markdown_and_html_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_email_docs.server import (
        create_gmail_draft_tool,
        create_google_doc_tool,
        replace_google_doc_body_tool,
    )

    monkeypatch.setenv("DRY_RUN", "true")
    with patch("mcp_email_docs.docs_tool.build_service") as docs_build, patch(
        "mcp_email_docs.gmail_tool.build_service"
    ) as gmail_build:
        created = json.loads(create_google_doc_tool(title="T", body=MD, format="markdown"))
        replaced = json.loads(
            replace_google_doc_body_tool(document=SAMPLE_ID, body=MD, format="markdown")
        )
        drafted = json.loads(
            create_gmail_draft_tool(
                to=["a@example.com"], subject="S", body="B", html_body="<p>B</p>"
            )
        )
        docs_build.assert_not_called()
        gmail_build.assert_not_called()

    assert created["format"] == replaced["format"] == "markdown"
    assert created["characters_written"] == len(MD_TEXT)
    assert drafted["html_body_bytes"] == len("<p>B</p>")
