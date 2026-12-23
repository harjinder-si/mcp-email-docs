"""Google Docs tools — append, create, replace body, and read."""

from __future__ import annotations

import logging
from typing import Any

from googleapiclient.errors import HttpError

from mcp_email_docs.auth import AuthError, build_service
from mcp_email_docs.config import Settings, load_settings
from mcp_email_docs.doc_markdown import (
    ParsedMarkdown,
    build_markdown_requests,
    parse_markdown,
)
from mcp_email_docs.errors import ErrorKind, ToolError, map_http_error
from mcp_email_docs.retry import call_with_retry
from mcp_email_docs.validation import (
    document_edit_url,
    extract_document_id,
    parse_append_doc_input,
    parse_create_doc_input,
    parse_replace_doc_input,
)

logger = logging.getLogger(__name__)


def build_append_request(text: str) -> dict[str, Any]:
    """Docs batchUpdate body: insertText at end of the document body segment."""
    return {
        "requests": [
            {
                "insertText": {
                    "text": text,
                    "endOfSegmentLocation": {},
                }
            }
        ]
    }


def append_to_google_doc(
    raw_args: dict[str, Any],
    *,
    settings: Settings | None = None,
    docs_service: Any | None = None,
) -> dict[str, Any]:
    """Validate and append text to a Google Doc (or dry-run)."""
    settings = settings or load_settings()
    payload = parse_append_doc_input(raw_args)
    insert_text = payload.text_to_insert()
    characters_appended = len(insert_text)
    doc_url = document_edit_url(payload.document_id)

    if settings.dry_run:
        logger.info(
            "DRY_RUN append_to_google_doc: document_id=%s characters=%d",
            payload.document_id,
            characters_appended,
        )
        return {
            "status": "dry_run",
            "document_id": payload.document_id,
            "characters_appended": characters_appended,
            "document_url": doc_url,
            "newline_before": payload.newline_before,
        }

    service = docs_service or build_service("docs", "v1", settings=settings)
    body = build_append_request(insert_text)

    def _execute() -> dict[str, Any]:
        return (
            service.documents()
            .batchUpdate(documentId=payload.document_id, body=body)
            .execute()
        )

    try:
        call_with_retry(_execute)
    except HttpError as exc:
        raise map_http_error(
            exc, service="docs", document_id=payload.document_id
        ) from exc
    except AuthError:
        raise
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected Docs append failure")
        raise ToolError(
            "Google Docs append failed due to an unexpected error.",
            ErrorKind.UPSTREAM,
        ) from exc

    logger.info(
        "append_to_google_doc ok document_id=%s characters=%d",
        payload.document_id,
        characters_appended,
    )
    return {
        "status": "appended",
        "document_id": payload.document_id,
        "characters_appended": characters_appended,
        "document_url": doc_url,
    }


def _run_docs_call(
    fn: Any, *, document_id: str | None, action: str
) -> dict[str, Any]:
    """Execute a Docs API call with retry and mapped errors."""
    try:
        return call_with_retry(fn)
    except HttpError as exc:
        raise map_http_error(exc, service="docs", document_id=document_id) from exc
    except AuthError:
        raise
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected Docs %s failure", action)
        raise ToolError(
            f"Google Docs {action} failed due to an unexpected error.",
            ErrorKind.UPSTREAM,
        ) from exc


def build_insert_at_start_request(text: str) -> dict[str, Any]:
    """Docs batchUpdate body: insertText at the start of an empty body."""
    return {"requests": [{"insertText": {"text": text, "location": {"index": 1}}}]}


def _delete_body_requests(body_end_index: int) -> list[dict[str, Any]]:
    """Delete the whole body, keeping the final newline Docs requires."""
    if body_end_index <= 2:
        return []
    return [
        {
            "deleteContentRange": {
                "range": {"startIndex": 1, "endIndex": body_end_index - 1}
            }
        }
    ]


def build_replace_request(text: str, body_end_index: int) -> dict[str, Any]:
    """Delete the whole body (keeping the final newline Docs requires), then insert."""
    requests = _delete_body_requests(body_end_index)
    requests.append({"insertText": {"text": text, "location": {"index": 1}}})
    return {"requests": requests}


def build_markdown_create_request(parsed: ParsedMarkdown) -> dict[str, Any]:
    """Insert stripped text into a new, empty doc and apply its formatting."""
    return {"requests": build_markdown_requests(parsed, index=1)}


def build_markdown_replace_request(
    parsed: ParsedMarkdown, body_end_index: int
) -> dict[str, Any]:
    """Delete the body, insert stripped text, clear inherited styles, apply formatting."""
    requests = _delete_body_requests(body_end_index)
    requests.extend(build_markdown_requests(parsed, index=1, reset_styles=True))
    return {"requests": requests}


def _written_text(body: str, fmt: str) -> tuple[str, ParsedMarkdown | None]:
    """Text that ends up in the doc (and that get_google_doc reads back)."""
    if fmt == "markdown":
        parsed = parse_markdown(body)
        return parsed.text, parsed
    return body, None


def _with_format(result: dict[str, Any], fmt: str) -> dict[str, Any]:
    """Plain-mode results keep their original shape; markdown results say so."""
    if fmt != "plain":
        result["format"] = fmt
    return result


def body_end_index(document: dict[str, Any]) -> int:
    content = (document.get("body") or {}).get("content") or []
    if not content:
        return 1
    return int(content[-1].get("endIndex", 1))


def document_plain_text(document: dict[str, Any]) -> str:
    """Body text from paragraph text runs, without Docs' trailing newline."""
    parts: list[str] = []
    for element in (document.get("body") or {}).get("content") or []:
        paragraph = element.get("paragraph")
        if not paragraph:
            continue
        for run in paragraph.get("elements") or []:
            text_run = run.get("textRun")
            if text_run and "content" in text_run:
                parts.append(text_run["content"])
    text = "".join(parts)
    return text[:-1] if text.endswith("\n") else text


def create_google_doc(
    raw_args: dict[str, Any],
    *,
    settings: Settings | None = None,
    docs_service: Any | None = None,
) -> dict[str, Any]:
    """Create a Google Doc with a title and a plain-text or Markdown-subset body."""
    settings = settings or load_settings()
    payload = parse_create_doc_input(raw_args)
    text, parsed = _written_text(payload.body, payload.format)

    if settings.dry_run:
        logger.info(
            "DRY_RUN create_google_doc: title_len=%d characters=%d format=%s",
            len(payload.title),
            len(text),
            payload.format,
        )
        return _with_format(
            {
                "status": "dry_run",
                "document_id": None,
                "document_url": None,
                "title": payload.title,
                "characters_written": len(text),
            },
            payload.format,
        )

    service = docs_service or build_service("docs", "v1", settings=settings)
    created = _run_docs_call(
        lambda: service.documents().create(body={"title": payload.title}).execute(),
        document_id=None,
        action="create",
    )
    document_id = created.get("documentId")
    if not document_id:
        raise ToolError(
            "Google Docs create succeeded but response lacked documentId",
            ErrorKind.UPSTREAM,
        )

    if parsed is None:
        insert = build_insert_at_start_request(payload.body)
    else:
        insert = build_markdown_create_request(parsed)
    _run_docs_call(
        lambda: service.documents()
        .batchUpdate(documentId=document_id, body=insert)
        .execute(),
        document_id=document_id,
        action="write",
    )

    logger.info(
        "create_google_doc ok document_id=%s characters=%d format=%s",
        document_id,
        len(text),
        payload.format,
    )
    return _with_format(
        {
            "status": "created",
            "document_id": document_id,
            "document_url": document_edit_url(document_id),
            "title": payload.title,
            "characters_written": len(text),
        },
        payload.format,
    )


def replace_google_doc_body(
    raw_args: dict[str, Any],
    *,
    settings: Settings | None = None,
    docs_service: Any | None = None,
) -> dict[str, Any]:
    """Replace the entire body of an existing Google Doc (plain text or Markdown subset)."""
    settings = settings or load_settings()
    payload = parse_replace_doc_input(raw_args)
    document_id = payload.document_id
    doc_url = document_edit_url(document_id)
    text, parsed = _written_text(payload.body, payload.format)

    if settings.dry_run:
        logger.info(
            "DRY_RUN replace_google_doc_body: document_id=%s characters=%d format=%s",
            document_id,
            len(text),
            payload.format,
        )
        return _with_format(
            {
                "status": "dry_run",
                "document_id": document_id,
                "document_url": doc_url,
                "characters_written": len(text),
            },
            payload.format,
        )

    service = docs_service or build_service("docs", "v1", settings=settings)
    current = _run_docs_call(
        lambda: service.documents().get(documentId=document_id).execute(),
        document_id=document_id,
        action="read",
    )
    end_index = body_end_index(current)
    if parsed is None:
        request = build_replace_request(payload.body, end_index)
    else:
        request = build_markdown_replace_request(parsed, end_index)
    _run_docs_call(
        lambda: service.documents()
        .batchUpdate(documentId=document_id, body=request)
        .execute(),
        document_id=document_id,
        action="replace",
    )

    logger.info(
        "replace_google_doc_body ok document_id=%s characters=%d format=%s",
        document_id,
        len(text),
        payload.format,
    )
    return _with_format(
        {
            "status": "replaced",
            "document_id": document_id,
            "document_url": doc_url,
            "characters_written": len(text),
        },
        payload.format,
    )


def get_google_doc(
    document: str,
    *,
    settings: Settings | None = None,
    docs_service: Any | None = None,
) -> dict[str, Any]:
    """Read a Google Doc's title and plain-text body."""
    settings = settings or load_settings()
    document_id = extract_document_id(document)
    doc_url = document_edit_url(document_id)

    if settings.dry_run:
        logger.info("DRY_RUN get_google_doc: document_id=%s", document_id)
        return {
            "status": "dry_run",
            "document_id": document_id,
            "document_url": doc_url,
            "title": None,
            "body": None,
        }

    service = docs_service or build_service("docs", "v1", settings=settings)
    doc = _run_docs_call(
        lambda: service.documents().get(documentId=document_id).execute(),
        document_id=document_id,
        action="read",
    )
    return {
        "status": "ok",
        "document_id": document_id,
        "document_url": doc_url,
        "title": doc.get("title"),
        "body": document_plain_text(doc),
    }
