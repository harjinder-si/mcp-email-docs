"""SendEmailInput validation and sanitizers (SE-V* core)."""

from __future__ import annotations

import pytest

from mcp_email_docs.validation import (
    MAX_BODY_BYTES,
    MAX_RECIPIENTS,
    MAX_SUBJECT_LEN,
    ValidationError,
    enforce_recipient_allowlist,
    normalize_email,
    parse_send_email_input,
    strip_header_injection,
)


def test_strip_header_injection() -> None:
    assert strip_header_injection("Hello\r\nBcc: evil@x.com") == "HelloBcc: evil@x.com"


def test_normalize_email_ok() -> None:
    assert normalize_email("  User+Tag@Example.COM ") == "user+tag@example.com"


def test_normalize_email_invalid() -> None:
    with pytest.raises(ValidationError):
        normalize_email("not-an-email")
    with pytest.raises(ValidationError):
        normalize_email("a@")
    with pytest.raises(ValidationError):
        normalize_email("")


def test_send_email_happy_path() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "Hi",
            "body": "Hello",
            "cc": ["b@example.com"],
            "bcc": ["c@example.com"],
        }
    )
    assert payload.to == ["a@example.com"]
    assert payload.cc == ["b@example.com"]
    assert payload.bcc == ["c@example.com"]
    assert payload.is_html is False


def test_se_v01_empty_to() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input({"to": [], "subject": "x", "body": "y"})


def test_se_v02_invalid_to() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {"to": ["not-an-email"], "subject": "x", "body": "y"}
        )


def test_se_v03_invalid_cc() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {
                "to": ["a@example.com"],
                "subject": "x",
                "body": "y",
                "cc": ["bad"],
            }
        )


def test_se_v05_empty_subject() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {"to": ["a@example.com"], "subject": "  ", "body": "y"}
        )


def test_se_v06_subject_too_long() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {
                "to": ["a@example.com"],
                "subject": "x" * (MAX_SUBJECT_LEN + 1),
                "body": "y",
            }
        )


def test_se_v07_subject_strips_crlf() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "Hello\r\nX-Injected: yes",
            "body": "y",
        }
    )
    assert "\r" not in payload.subject
    assert "\n" not in payload.subject
    assert payload.subject == "HelloX-Injected: yes"


def test_se_v09_empty_body() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {"to": ["a@example.com"], "subject": "x", "body": ""}
        )


def test_se_v10_body_too_large() -> None:
    body = "a" * (MAX_BODY_BYTES + 1)
    with pytest.raises(ValidationError, match="maximum size"):
        parse_send_email_input(
            {"to": ["a@example.com"], "subject": "x", "body": body}
        )


def test_se_v11_too_many_recipients() -> None:
    recipients = [f"u{i}@example.com" for i in range(MAX_RECIPIENTS + 1)]
    with pytest.raises(ValidationError, match="recipients"):
        parse_send_email_input(
            {"to": recipients, "subject": "x", "body": "y"}
        )


def test_se_v14_invalid_reply_to() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {
                "to": ["a@example.com"],
                "subject": "x",
                "body": "y",
                "reply_to": "nope",
            }
        )


def test_extra_fields_forbidden() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {
                "to": ["a@example.com"],
                "subject": "x",
                "body": "y",
                "unexpected": True,
            }
        )


def test_allowlist_blocks_outside_domain() -> None:
    with pytest.raises(ValidationError, match="ALLOWED_RECIPIENT_DOMAINS"):
        enforce_recipient_allowlist(
            ["ok@example.com", "bad@other.com"],
            frozenset({"example.com"}),
        )


def test_allowlist_case_insensitive() -> None:
    enforce_recipient_allowlist(
        ["user@Example.COM"],
        frozenset({"example.com"}),
    )


def test_append_doc_url_and_id_same() -> None:
    from mcp_email_docs.validation import extract_document_id, parse_append_doc_input

    doc_id = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
    url = f"https://docs.google.com/document/d/{doc_id}/edit"
    assert extract_document_id(doc_id) == extract_document_id(url)
    payload = parse_append_doc_input({"document": url, "text": "note"})
    assert payload.document_id == doc_id


def test_se_v04_duplicate_addresses_allowed() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "cc": ["a@example.com"],
            "bcc": ["a@example.com"],
            "subject": "x",
            "body": "y",
        }
    )
    assert payload.to == ["a@example.com"]
    assert payload.cc == ["a@example.com"]
    assert payload.bcc == ["a@example.com"]


def test_se_v08_address_crlf_rejected() -> None:
    """Strip-or-reject: CR/LF in address fields must not reach MIME (reject)."""
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {
                "to": ["a@example.com\r\nBcc: evil@x.com"],
                "subject": "x",
                "body": "y",
            }
        )


def test_se_v12_is_html_true() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "x",
            "body": "not really html",
            "is_html": True,
        }
    )
    assert payload.is_html is True


def test_se_v13_is_html_false_keeps_tags_literal() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "x",
            "body": "<b>literal</b>",
            "is_html": False,
        }
    )
    assert payload.is_html is False
    assert payload.body == "<b>literal</b>"


def test_se_v15_reply_to_omitted() -> None:
    payload = parse_send_email_input(
        {"to": ["a@example.com"], "subject": "x", "body": "y"}
    )
    assert payload.reply_to is None


def test_se_v16_unicode_subject_body() -> None:
    payload = parse_send_email_input(
        {
            "to": ["a@example.com"],
            "subject": "你好 🎉",
            "body": "Café — مرحبا",
        }
    )
    assert "🎉" in payload.subject
    assert "Café" in payload.body


def test_se_v18_email_whitespace_trimmed() -> None:
    payload = parse_send_email_input(
        {
            "to": ["  a@example.com  "],
            "subject": "x",
            "body": "y",
        }
    )
    assert payload.to == ["a@example.com"]


def test_se_v19_plus_addressing() -> None:
    payload = parse_send_email_input(
        {
            "to": ["user+tag@gmail.com"],
            "subject": "x",
            "body": "y",
        }
    )
    assert payload.to == ["user+tag@gmail.com"]


def test_se_l02_allowlist_all_inside() -> None:
    enforce_recipient_allowlist(
        ["a@example.com", "b@example.com"],
        frozenset({"example.com"}),
    )


def test_se_l03_empty_allowlist_allows_all() -> None:
    enforce_recipient_allowlist(["anyone@anywhere.org"], frozenset())


def test_se_l05_cc_outside_allowlist_denied() -> None:
    with pytest.raises(ValidationError, match="ALLOWED_RECIPIENT_DOMAINS"):
        enforce_recipient_allowlist(
            ["ok@example.com", "bad@other.com"],
            frozenset({"example.com"}),
        )


def test_mcp04_wrong_type_to_as_string() -> None:
    with pytest.raises(ValidationError):
        parse_send_email_input(
            {"to": "a@example.com", "subject": "x", "body": "y"}
        )


def test_ad_v13_unicode_append_text() -> None:
    from mcp_email_docs.validation import parse_append_doc_input

    payload = parse_append_doc_input(
        {
            "document": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms",
            "text": "שלום 🌟",
        }
    )
    assert "🌟" in payload.text
