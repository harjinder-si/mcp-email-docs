"""Typed tool errors and mapping from exceptions → MCP-safe messages."""

from __future__ import annotations

from enum import Enum
from typing import Any

from googleapiclient.errors import HttpError

from mcp_email_docs.auth import AuthError
from mcp_email_docs.validation import ValidationError


class ErrorKind(str, Enum):
    VALIDATION = "validation_error"
    AUTH = "auth_error"
    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    RATE_LIMITED = "rate_limited"
    UPSTREAM = "upstream_error"


class ToolError(Exception):
    """Actionable tool failure without a stack trace for the MCP client."""

    def __init__(self, message: str, kind: ErrorKind) -> None:
        self.message = message
        self.kind = kind
        super().__init__(message)


class RateLimitError(ToolError):
    def __init__(self, message: str) -> None:
        super().__init__(message, ErrorKind.RATE_LIMITED)


def http_status(exc: HttpError) -> int | None:
    if exc.resp is None:
        return None
    try:
        return int(exc.resp.status)
    except (TypeError, ValueError):
        return None


def is_retryable_http_error(exc: BaseException) -> bool:
    if isinstance(exc, HttpError):
        status = http_status(exc)
        return status in {429, 500, 502, 503, 504}
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    return False


def map_http_error(
    exc: HttpError,
    *,
    service: str,
    document_id: str | None = None,
) -> ToolError:
    """Map a Google API HttpError to a ToolError."""
    status = http_status(exc)
    label = "Gmail" if service == "gmail" else "Google Docs"

    if status == 401:
        return ToolError(
            f"{label} authentication failed. Run: python -m mcp_email_docs auth",
            ErrorKind.AUTH,
        )
    if status == 403:
        if service == "docs" and document_id:
            return ToolError(
                f"Permission denied for Google Doc {document_id}. "
                "Ensure the authenticated account can edit the document.",
                ErrorKind.PERMISSION_DENIED,
            )
        return ToolError(
            f"{label} permission denied. Check API enablement and OAuth scopes.",
            ErrorKind.PERMISSION_DENIED,
        )
    if status == 404:
        if document_id:
            return ToolError(
                f"Google Doc not found: {document_id}",
                ErrorKind.NOT_FOUND,
            )
        return ToolError(f"{label} resource not found.", ErrorKind.NOT_FOUND)
    if status == 429:
        return ToolError(
            f"{label} rate limited. Try again later.",
            ErrorKind.RATE_LIMITED,
        )
    if status is not None and status >= 500:
        return ToolError(
            f"{label} API temporary failure (HTTP {status}). Try again later.",
            ErrorKind.UPSTREAM,
        )
    return ToolError(
        f"{label} API error (HTTP {status}).",
        ErrorKind.UPSTREAM,
    )


def to_tool_error(exc: BaseException, *, document_id: str | None = None) -> ToolError:
    """Convert any exception into a client-safe ToolError (no stack traces)."""
    if isinstance(exc, ToolError):
        return exc
    if isinstance(exc, ValidationError):
        return ToolError(str(exc), ErrorKind.VALIDATION)
    if isinstance(exc, AuthError):
        return ToolError(str(exc), ErrorKind.AUTH)
    if isinstance(exc, HttpError):
        # Generic mapping when service context is unknown
        status = http_status(exc)
        if status == 404:
            return map_http_error(exc, service="docs", document_id=document_id)
        if status in {401, 403, 429} or (status is not None and status >= 500):
            return map_http_error(exc, service="gmail", document_id=document_id)
        return ToolError("Upstream API error.", ErrorKind.UPSTREAM)
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return ToolError(
            "Network error talking to Google APIs. Try again later.",
            ErrorKind.UPSTREAM,
        )
    # Never forward raw exception strings that may contain secrets/paths noise
    return ToolError(
        "Unexpected server error. Check server logs for details.",
        ErrorKind.UPSTREAM,
    )


def client_error_message(exc: BaseException, *, document_id: str | None = None) -> str:
    """Short message suitable for MCP tool error content."""
    err = to_tool_error(exc, document_id=document_id)
    return f"{err.kind.value}: {err.message}"
