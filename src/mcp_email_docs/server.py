"""FastMCP application — tool registration and transports."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, Literal

from mcp.server.fastmcp import FastMCP
from starlette.types import ASGIApp

from mcp_email_docs import __version__
from mcp_email_docs.http_auth import BearerTokenMiddleware
from mcp_email_docs.logging_setup import setup_logging

if TYPE_CHECKING:
    from mcp_email_docs.config import Settings

logger = logging.getLogger(__name__)

mcp = FastMCP(
    name="email-docs",
    instructions=(
        "MCP server for the user's Gmail (send email, create drafts) and Google Docs "
        "(create, replace body, append, read). Only use these tools when the user "
        "explicitly asks. Confirm recipients and content with the user before "
        "sending email. create_gmail_draft never sends."
    ),
)


def create_server() -> FastMCP:
    """Return the shared FastMCP instance."""
    return mcp


def _raise_tool_error(exc: BaseException, *, document_id: str | None = None) -> None:
    """Log safely and raise a short RuntimeError for FastMCP (no client stack traces)."""
    from mcp_email_docs.errors import ErrorKind, ToolError, client_error_message, to_tool_error

    err = to_tool_error(exc, document_id=document_id)
    if err.kind == ErrorKind.UPSTREAM and not isinstance(exc, ToolError):
        logger.exception("Tool upstream failure kind=%s", err.kind.value)
    else:
        logger.warning("Tool failed kind=%s message=%s", err.kind.value, err.message)
    raise RuntimeError(client_error_message(exc, document_id=document_id)) from None


@mcp.tool(
    name="send_email",
    description=(
        "Send an email from the user's Gmail account. "
        "Use only when the user explicitly asks to send an email. "
        "Confirm the recipients, subject, and body with the user before calling. "
        "Do not use for drafting-only requests."
    ),
)
def send_email_tool(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    is_html: bool = False,
    reply_to: str | None = None,
) -> str:
    """Send email via Gmail.

    Args:
        to: Primary recipient email addresses (at least one).
        subject: Email subject line.
        body: Email body (plain text by default; HTML if is_html is true).
        cc: Optional CC recipient addresses.
        bcc: Optional BCC recipient addresses.
        is_html: If true, send body as HTML instead of plain text.
        reply_to: Optional Reply-To address.
    """
    from mcp_email_docs.config import load_settings
    from mcp_email_docs.gmail_tool import send_email

    args: dict[str, Any] = {
        "to": to,
        "subject": subject,
        "body": body,
        "cc": cc or [],
        "bcc": bcc or [],
        "is_html": is_html,
        "reply_to": reply_to,
    }

    try:
        settings = load_settings()
        result = send_email(args, settings=settings)
        return json.dumps(result)
    except Exception as exc:  # noqa: BLE001 — mapped via errors.to_tool_error
        _raise_tool_error(exc)


@mcp.tool(
    name="append_to_google_doc",
    description=(
        "Append plain text to the end of an existing Google Doc. "
        "Use only when the user explicitly asks to add text to a Google Doc. "
        "Confirm the document and the text with the user before calling. "
        "Accepts a document ID or a full docs.google.com URL."
    ),
)
def append_to_google_doc_tool(
    document: str,
    text: str,
    newline_before: bool = True,
) -> str:
    """Append text to the end of a Google Doc.

    Args:
        document: Google Doc ID or full Google Docs URL.
        text: Plain text to append at the end of the document body.
        newline_before: If true (default), insert a line break before the text.
    """
    from mcp_email_docs.config import load_settings
    from mcp_email_docs.docs_tool import append_to_google_doc
    from mcp_email_docs.validation import extract_document_id

    args: dict[str, Any] = {
        "document": document,
        "text": text,
        "newline_before": newline_before,
    }

    document_id = None
    try:
        document_id = extract_document_id(document)
    except Exception:  # noqa: BLE001
        document_id = None

    try:
        settings = load_settings()
        result = append_to_google_doc(args, settings=settings)
        return json.dumps(result)
    except Exception as exc:  # noqa: BLE001
        _raise_tool_error(exc, document_id=document_id)


def _safe_document_id(document: str) -> str | None:
    from mcp_email_docs.validation import extract_document_id

    try:
        return extract_document_id(document)
    except Exception:  # noqa: BLE001
        return None


_MARKDOWN_FORMAT_HELP = (
    'format="plain" (default) writes body verbatim. format="markdown" supports only: '
    '"# ", "## ", "### " line prefixes (headings 1-3); "- " or "• " line prefixes '
    '(bulleted list); "1. " line prefixes (numbered list); and **bold** pairs anywhere '
    "in a line. Markers are removed from the written text; everything else, including "
    "unmatched asterisks and lines of --- or ─, is written as plain text."
)


@mcp.tool(
    name="create_google_doc",
    description=(
        "Create a new Google Doc with a title and a body. "
        f"{_MARKDOWN_FORMAT_HELP} "
        "Returns document_id and document_url. "
        "Use only when the user explicitly asks to create a document."
    ),
)
def create_google_doc_tool(
    title: str,
    body: str,
    format: Literal["plain", "markdown"] = "plain",  # noqa: A002 — public tool parameter name
) -> str:
    """Create a Google Doc.

    Args:
        title: Document title.
        body: Document body text (line breaks preserved).
        format: "plain" writes body as-is; "markdown" applies the supported subset.
    """
    from mcp_email_docs.config import load_settings
    from mcp_email_docs.docs_tool import create_google_doc

    try:
        settings = load_settings()
        result = create_google_doc(
            {"title": title, "body": body, "format": format}, settings=settings
        )
        return json.dumps(result)
    except Exception as exc:  # noqa: BLE001
        _raise_tool_error(exc)


@mcp.tool(
    name="replace_google_doc_body",
    description=(
        "Replace the entire body of an existing Google Doc, keeping the same document "
        "ID and title. "
        f"{_MARKDOWN_FORMAT_HELP} "
        "In markdown mode existing headings, bullets and text styles are cleared first. "
        "Returns document_id and document_url. "
        "Use only when the user explicitly asks to overwrite a document. "
        "Accepts a document ID or a full docs.google.com URL."
    ),
)
def replace_google_doc_body_tool(
    document: str,
    body: str,
    format: Literal["plain", "markdown"] = "plain",  # noqa: A002 — public tool parameter name
) -> str:
    """Overwrite a Google Doc body.

    Args:
        document: Google Doc ID or full Google Docs URL.
        body: Text that replaces the whole body (line breaks preserved).
        format: "plain" writes body as-is; "markdown" applies the supported subset.
    """
    from mcp_email_docs.config import load_settings
    from mcp_email_docs.docs_tool import replace_google_doc_body

    document_id = _safe_document_id(document)
    try:
        settings = load_settings()
        result = replace_google_doc_body(
            {"document": document, "body": body, "format": format}, settings=settings
        )
        return json.dumps(result)
    except Exception as exc:  # noqa: BLE001
        _raise_tool_error(exc, document_id=document_id)


@mcp.tool(
    name="get_google_doc",
    description=(
        "Read a Google Doc and return its document_id, document_url, title, and "
        "plain-text body. Read-only; formatting is not returned. "
        "Read-back rule: body is the text of every paragraph joined in order, with the "
        "document's single final newline removed. List bullets and numbers are not part "
        "of the text. So for a doc written by create_google_doc or "
        "replace_google_doc_body: with format=plain, body equals the body that was "
        "written; with format=markdown, body equals the written body after line endings "
        'are normalized to "\\n", the leading "# ", "## ", "### ", "- ", "• " or "N. " '
        "marker (and any further spaces after it) is removed from each line that starts "
        'with one and has text after it, and each matched "**" pair is removed. '
        "All other characters are returned unchanged. "
        "Accepts a document ID or a full docs.google.com URL."
    ),
)
def get_google_doc_tool(document: str) -> str:
    """Read a Google Doc.

    Args:
        document: Google Doc ID or full Google Docs URL.
    """
    from mcp_email_docs.config import load_settings
    from mcp_email_docs.docs_tool import get_google_doc

    document_id = _safe_document_id(document)
    try:
        settings = load_settings()
        result = get_google_doc(document, settings=settings)
        return json.dumps(result)
    except Exception as exc:  # noqa: BLE001
        _raise_tool_error(exc, document_id=document_id)


@mcp.tool(
    name="create_gmail_draft",
    description=(
        "Save an email as a draft in the user's Gmail account. The body is plain text; "
        "pass the optional html_body to also include an HTML version (the draft is then "
        "multipart/alternative with body as the plain-text fallback). "
        "Never sends; the user reviews and sends it from Gmail. Returns draft_id. "
        "Use only when the user explicitly asks for a draft."
    ),
)
def create_gmail_draft_tool(
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    html_body: str | None = None,
) -> str:
    """Create a Gmail draft.

    Args:
        to: Primary recipient email addresses (at least one).
        subject: Email subject line.
        body: Plain text email body (the fallback part when html_body is set).
        cc: Optional CC recipient addresses.
        html_body: Optional HTML version of the body.
    """
    from mcp_email_docs.config import load_settings
    from mcp_email_docs.gmail_tool import create_gmail_draft

    args: dict[str, Any] = {"to": to, "subject": subject, "body": body, "cc": cc or []}
    if html_body is not None:
        args["html_body"] = html_body
    try:
        settings = load_settings()
        result = create_gmail_draft(args, settings=settings)
        return json.dumps(result)
    except Exception as exc:  # noqa: BLE001
        _raise_tool_error(exc)


def run_stdio() -> None:
    """Start the MCP server on stdio. Logs go to stderr only."""
    setup_logging()
    logger.info("Starting mcp-email-docs %s (transport=stdio)", __version__)
    mcp.run(transport="stdio")


def configure_http(settings: Settings) -> None:
    """Apply host/port/Origin policy to the shared FastMCP instance."""
    from mcp_email_docs.config import build_transport_security

    mcp.settings.host = settings.mcp_host
    mcp.settings.port = settings.mcp_port
    mcp.settings.transport_security = build_transport_security(settings)
    # Force session manager to pick up new security settings on next app build
    mcp._session_manager = None  # noqa: SLF001 — FastMCP has no public reset API


def build_http_app(settings: Settings) -> ASGIApp:
    """Build the Streamable HTTP ASGI app with bearer auth when configured."""
    configure_http(settings)
    inner = mcp.streamable_http_app()
    return BearerTokenMiddleware(inner, expected_token=settings.mcp_auth_token)


def run_http(settings: Settings | None = None) -> None:
    """Start the MCP server on Streamable HTTP (MCP_HOST / MCP_PORT)."""
    import uvicorn

    from mcp_email_docs.config import load_settings

    settings = settings or load_settings()
    setup_logging()
    has_token = bool((settings.mcp_auth_token or "").strip())
    logger.info(
        "Starting mcp-email-docs %s (transport=http host=%s port=%s bearer=%s)",
        __version__,
        settings.mcp_host,
        settings.mcp_port,
        "required" if has_token else "optional",
    )
    app = build_http_app(settings)
    uvicorn.run(
        app,
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_level="info",
        access_log=False,
    )


def _bootstrap_token(settings: Settings) -> None:
    """Materialize GOOGLE_TOKEN_JSON before serving; tools report auth errors later."""
    from mcp_email_docs.auth import AuthError, bootstrap_token_file

    setup_logging()
    try:
        bootstrap_token_file(settings)
    except AuthError as exc:
        logger.error("%s", exc)


def run_server(settings: Settings | None = None) -> None:
    """Start the MCP server on the transport selected by settings."""
    from mcp_email_docs.config import load_settings

    settings = settings or load_settings()
    _bootstrap_token(settings)
    if settings.is_http:
        run_http(settings)
    else:
        run_stdio()
