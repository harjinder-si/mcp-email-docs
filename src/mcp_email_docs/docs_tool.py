"""append_to_google_doc tool — Docs API insertText at end of body."""

from __future__ import annotations

import logging
from typing import Any

from googleapiclient.errors import HttpError

from mcp_email_docs.auth import AuthError, build_service
from mcp_email_docs.config import Settings, load_settings
from mcp_email_docs.errors import ErrorKind, ToolError, map_http_error
from mcp_email_docs.retry import call_with_retry
from mcp_email_docs.validation import (
    document_edit_url,
    parse_append_doc_input,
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
