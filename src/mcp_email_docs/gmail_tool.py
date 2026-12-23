"""send_email tool — MIME build, Gmail API send, dry-run."""

from __future__ import annotations

import base64
import logging
from email.message import EmailMessage
from typing import Any

from googleapiclient.errors import HttpError

from mcp_email_docs.auth import AuthError, build_service
from mcp_email_docs.config import Settings, load_settings
from mcp_email_docs.errors import ErrorKind, ToolError, map_http_error
from mcp_email_docs.limits import (
    SendRateLimiter,
    check_send_rate_limit,
    record_successful_send,
)
from mcp_email_docs.retry import call_with_retry
from mcp_email_docs.validation import (
    DraftEmailInput,
    SendEmailInput,
    enforce_recipient_allowlist,
    parse_draft_email_input,
    parse_send_email_input,
)

logger = logging.getLogger(__name__)


def build_mime_message(payload: SendEmailInput, *, sender: str | None = None) -> EmailMessage:
    """Build a MIME message from validated input."""
    msg = EmailMessage()
    msg["To"] = ", ".join(payload.to)
    msg["Subject"] = payload.subject
    if payload.cc:
        msg["Cc"] = ", ".join(payload.cc)
    if payload.reply_to:
        msg["Reply-To"] = payload.reply_to
    if sender:
        msg["From"] = sender

    subtype = "html" if payload.is_html else "plain"
    msg.set_content(payload.body, subtype=subtype)

    # Include Bcc in the raw MIME so Gmail delivers BCC recipients.
    if payload.bcc:
        msg["Bcc"] = ", ".join(payload.bcc)

    return msg


def mime_to_gmail_raw(msg: EmailMessage) -> str:
    """Base64url-encode a MIME message for Gmail `users.messages.send`."""
    raw_bytes = msg.as_bytes()
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii")


def send_email(
    raw_args: dict[str, Any],
    *,
    settings: Settings | None = None,
    gmail_service: Any | None = None,
    rate_limiter: SendRateLimiter | None = None,
) -> dict[str, Any]:
    """Validate and send (or dry-run) an email.

    Raises ValidationError, AuthError, RateLimitError, or ToolError on failure.
    """
    settings = settings or load_settings()
    payload = parse_send_email_input(raw_args)
    enforce_recipient_allowlist(
        payload.all_recipients(),
        settings.allowed_recipient_domains,
    )

    if settings.dry_run:
        # Counts/lengths only — never log full recipients or body (CF-08)
        logger.info(
            "DRY_RUN send_email: to=%d cc=%d bcc=%d subject_len=%d body_bytes=%d",
            len(payload.to),
            len(payload.cc),
            len(payload.bcc),
            len(payload.subject),
            len(payload.body.encode("utf-8")),
        )
        return {
            "status": "dry_run",
            "message_id": None,
            "thread_id": None,
            "to": payload.to,
            "cc": payload.cc,
            "bcc": payload.bcc,
            "subject": payload.subject,
            "is_html": payload.is_html,
            "body_bytes": len(payload.body.encode("utf-8")),
        }

    check_send_rate_limit(rate_limiter)

    service = gmail_service or build_service("gmail", "v1", settings=settings)
    msg = build_mime_message(payload)
    raw = mime_to_gmail_raw(msg)

    def _execute() -> dict[str, Any]:
        return (
            service.users()
            .messages()
            .send(userId="me", body={"raw": raw})
            .execute()
        )

    try:
        sent = call_with_retry(_execute)
    except HttpError as exc:
        raise map_http_error(exc, service="gmail") from exc
    except AuthError:
        raise
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected Gmail send failure")
        raise ToolError(
            "Gmail send failed due to an unexpected error.",
            ErrorKind.UPSTREAM,
        ) from exc

    message_id = sent.get("id")
    thread_id = sent.get("threadId")
    if not message_id:
        raise ToolError(
            "Gmail send succeeded but response lacked message id",
            ErrorKind.UPSTREAM,
        )

    record_successful_send(rate_limiter)
    logger.info("send_email ok message_id=%s thread_id=%s", message_id, thread_id)
    return {
        "status": "sent",
        "message_id": message_id,
        "thread_id": thread_id,
    }


def build_draft_message(payload: DraftEmailInput) -> EmailMessage:
    """MIME message for a Gmail draft.

    Plain text only, or multipart/alternative (text/plain + text/html) when
    html_body is set.
    """
    msg = EmailMessage()
    msg["To"] = ", ".join(payload.to)
    msg["Subject"] = payload.subject
    if payload.cc:
        msg["Cc"] = ", ".join(payload.cc)
    if payload.html_body is None:
        msg.set_content(payload.body, subtype="plain")
        return msg
    msg.set_content(payload.body, subtype="plain", charset="utf-8")
    msg.add_alternative(payload.html_body, subtype="html", charset="utf-8")
    return msg


def create_gmail_draft(
    raw_args: dict[str, Any],
    *,
    settings: Settings | None = None,
    gmail_service: Any | None = None,
) -> dict[str, Any]:
    """Validate and save (or dry-run) a Gmail draft. Never sends."""
    settings = settings or load_settings()
    payload = parse_draft_email_input(raw_args)
    enforce_recipient_allowlist(
        payload.all_recipients(),
        settings.allowed_recipient_domains,
    )

    if settings.dry_run:
        logger.info(
            "DRY_RUN create_gmail_draft: to=%d cc=%d subject_len=%d body_bytes=%d",
            len(payload.to),
            len(payload.cc),
            len(payload.subject),
            len(payload.body.encode("utf-8")),
        )
        result: dict[str, Any] = {
            "status": "dry_run",
            "draft_id": None,
            "message_id": None,
            "to": payload.to,
            "cc": payload.cc,
            "subject": payload.subject,
            "body_bytes": len(payload.body.encode("utf-8")),
        }
        if payload.html_body is not None:
            result["html_body_bytes"] = len(payload.html_body.encode("utf-8"))
        return result

    service = gmail_service or build_service("gmail", "v1", settings=settings)
    raw = mime_to_gmail_raw(build_draft_message(payload))

    def _execute() -> dict[str, Any]:
        return (
            service.users()
            .drafts()
            .create(userId="me", body={"message": {"raw": raw}})
            .execute()
        )

    try:
        draft = call_with_retry(_execute)
    except HttpError as exc:
        raise map_http_error(exc, service="gmail") from exc
    except AuthError:
        raise
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected Gmail draft failure")
        raise ToolError(
            "Gmail draft creation failed due to an unexpected error.",
            ErrorKind.UPSTREAM,
        ) from exc

    draft_id = draft.get("id")
    if not draft_id:
        raise ToolError(
            "Gmail draft created but response lacked draft id",
            ErrorKind.UPSTREAM,
        )
    message_id = (draft.get("message") or {}).get("id")
    logger.info("create_gmail_draft ok draft_id=%s", draft_id)
    return {
        "status": "drafted",
        "draft_id": draft_id,
        "message_id": message_id,
    }
