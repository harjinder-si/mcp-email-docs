"""Pydantic models and sanitizers for tool inputs."""

from __future__ import annotations

import re
from email.utils import parseaddr
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DocFormat = Literal["plain", "markdown"]

MAX_SUBJECT_LEN = 998
MAX_BODY_BYTES = 100 * 1024
MAX_APPEND_BYTES = MAX_BODY_BYTES
MAX_RECIPIENTS = 20

# Practical address check after parseaddr (not full RFC 5322)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Google Docs URL or raw document ID
_DOC_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?docs\.google\.com/document/d/([a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)
_DOC_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{10,}$")


class ValidationError(ValueError):
    """Invalid tool input — maps to an MCP tool error."""


def strip_header_injection(value: str) -> str:
    """Remove CR/LF that could smuggle MIME/email headers."""
    return value.replace("\r", "").replace("\n", "")


def normalize_email(value: str) -> str:
    """Trim, strip header injection, and validate a single email address."""
    cleaned = strip_header_injection(value).strip()
    if not cleaned:
        raise ValidationError("Email address must not be empty.")
    _, addr = parseaddr(cleaned)
    candidate = (addr or cleaned).strip().lower()
    if not _EMAIL_RE.match(candidate):
        raise ValidationError(f"Invalid email address: {value!r}")
    # Reject if parseaddr extracted something that still looks like a display name abuse
    if any(ch in candidate for ch in ("<", ">", '"')):
        raise ValidationError(f"Invalid email address: {value!r}")
    return candidate


def email_domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower()


def enforce_recipient_allowlist(
    addresses: list[str],
    allowed_domains: frozenset[str],
) -> None:
    """Deny the call if any recipient domain is outside the allowlist."""
    if not allowed_domains:
        return
    blocked = sorted(
        {addr for addr in addresses if email_domain(addr) not in allowed_domains}
    )
    if blocked:
        domains = ", ".join(sorted(allowed_domains))
        raise ValidationError(
            f"Recipients not allowed by ALLOWED_RECIPIENT_DOMAINS ({domains}): "
            f"{', '.join(blocked)}"
        )


class SendEmailInput(BaseModel):
    """Validated input for the send_email tool."""

    model_config = {"extra": "forbid"}

    to: list[str] = Field(..., min_length=1, description="Primary recipients")
    subject: str = Field(..., description="Email subject (max 998 characters)")
    body: str = Field(..., description="Email body (plain text or HTML)")
    cc: list[str] = Field(default_factory=list, description="CC recipients")
    bcc: list[str] = Field(default_factory=list, description="BCC recipients")
    is_html: bool = Field(default=False, description="If true, body is HTML")
    reply_to: str | None = Field(default=None, description="Optional Reply-To address")

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        cleaned = strip_header_injection(value).strip()
        if not cleaned:
            raise ValueError("subject must not be empty")
        if len(cleaned) > MAX_SUBJECT_LEN:
            raise ValueError(f"subject must be at most {MAX_SUBJECT_LEN} characters")
        return cleaned

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str) -> str:
        if value is None or value.strip() == "":
            raise ValueError("body must not be empty")
        size = len(value.encode("utf-8"))
        if size > MAX_BODY_BYTES:
            raise ValueError(
                f"body exceeds maximum size of {MAX_BODY_BYTES} bytes ({size} bytes)"
            )
        return value

    @field_validator("to", "cc", "bcc", mode="before")
    @classmethod
    def coerce_list(cls, value: object) -> object:
        if value is None:
            return []
        return value

    @field_validator("to", "cc", "bcc")
    @classmethod
    def validate_addresses(cls, value: list[str]) -> list[str]:
        return [normalize_email(addr) for addr in value]

    @field_validator("reply_to")
    @classmethod
    def validate_reply_to(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "":
            return None
        return normalize_email(value)

    @model_validator(mode="after")
    def validate_recipient_caps(self) -> SendEmailInput:
        if not self.to:
            raise ValueError("to must contain at least one email address")
        total = len(self.to) + len(self.cc) + len(self.bcc)
        if total > MAX_RECIPIENTS:
            raise ValueError(
                f"at most {MAX_RECIPIENTS} recipients allowed across to/cc/bcc "
                f"(got {total})"
            )
        return self

    def all_recipients(self) -> list[str]:
        return [*self.to, *self.cc, *self.bcc]


def parse_send_email_input(data: dict) -> SendEmailInput:
    """Parse and validate raw tool arguments; raise ValidationError on failure."""
    try:
        return SendEmailInput.model_validate(data)
    except ValidationError:
        raise
    except Exception as exc:  # pydantic.ValidationError and others
        raise ValidationError(str(exc)) from exc


def extract_document_id(document: str) -> str:
    """Extract a Google Doc ID from a raw ID or Docs URL."""
    cleaned = document.strip()
    if not cleaned:
        raise ValidationError("document must not be empty")

    match = _DOC_URL_RE.search(cleaned)
    if match:
        return match.group(1)

    # Reject other URLs that are not Google Docs links
    lowered = cleaned.lower()
    if "://" in cleaned or lowered.startswith("docs.google.com"):
        raise ValidationError(
            f"Could not extract a Google Doc ID from URL: {document!r}"
        )

    if _DOC_ID_RE.match(cleaned):
        return cleaned

    raise ValidationError(
        f"Invalid Google Doc ID or URL: {document!r}. "
        "Provide a document ID or a docs.google.com/document/d/… link."
    )


def document_edit_url(document_id: str) -> str:
    return f"https://docs.google.com/document/d/{document_id}/edit"


class AppendDocInput(BaseModel):
    """Validated input for the append_to_google_doc tool."""

    model_config = {"extra": "forbid"}

    document: str = Field(
        ...,
        description="Google Doc ID or full docs.google.com URL",
    )
    text: str = Field(..., description="Plain text to append at the end of the doc")
    newline_before: bool = Field(
        default=True,
        description="If true, insert a newline before the text",
    )

    @field_validator("document")
    @classmethod
    def validate_document(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("document must not be empty")
        # Fail fast if ID/URL cannot be resolved
        extract_document_id(cleaned)
        return cleaned

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if value is None or value.strip() == "":
            raise ValueError("text must not be empty")
        # Strip NUL only; preserve intentional newlines in append text
        if "\x00" in value:
            value = value.replace("\x00", "")
        size = len(value.encode("utf-8"))
        if size > MAX_APPEND_BYTES:
            raise ValueError(
                f"text exceeds maximum size of {MAX_APPEND_BYTES} bytes ({size} bytes)"
            )
        return value

    @property
    def document_id(self) -> str:
        return extract_document_id(self.document)

    def text_to_insert(self) -> str:
        if self.newline_before:
            return "\n" + self.text
        return self.text


def parse_append_doc_input(data: dict) -> AppendDocInput:
    """Parse and validate append_to_google_doc arguments."""
    try:
        return AppendDocInput.model_validate(data)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


MAX_DOC_TITLE_LEN = 256


def _validate_doc_body(value: str) -> str:
    """Non-empty plain text; NUL stripped, newlines preserved."""
    if value is None or value.strip() == "":
        raise ValueError("body must not be empty")
    if "\x00" in value:
        value = value.replace("\x00", "")
    size = len(value.encode("utf-8"))
    if size > MAX_BODY_BYTES:
        raise ValueError(
            f"body exceeds maximum size of {MAX_BODY_BYTES} bytes ({size} bytes)"
        )
    return value


class CreateDocInput(BaseModel):
    """Validated input for the create_google_doc tool."""

    model_config = {"extra": "forbid"}

    title: str = Field(..., description="Document title")
    body: str = Field(..., description="Plain text body")
    format: DocFormat = Field(default="plain", description="plain or markdown")

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = strip_header_injection(value).strip()
        if not cleaned:
            raise ValueError("title must not be empty")
        if len(cleaned) > MAX_DOC_TITLE_LEN:
            raise ValueError(f"title must be at most {MAX_DOC_TITLE_LEN} characters")
        return cleaned

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str) -> str:
        return _validate_doc_body(value)


class ReplaceDocInput(BaseModel):
    """Validated input for the replace_google_doc_body tool."""

    model_config = {"extra": "forbid"}

    document: str = Field(..., description="Google Doc ID or full docs.google.com URL")
    body: str = Field(..., description="Plain text that replaces the whole body")
    format: DocFormat = Field(default="plain", description="plain or markdown")

    @field_validator("document")
    @classmethod
    def validate_document(cls, value: str) -> str:
        cleaned = value.strip()
        extract_document_id(cleaned)
        return cleaned

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str) -> str:
        return _validate_doc_body(value)

    @property
    def document_id(self) -> str:
        return extract_document_id(self.document)


class DraftEmailInput(BaseModel):
    """Validated input for the create_gmail_draft tool."""

    model_config = {"extra": "forbid"}

    to: list[str] = Field(..., min_length=1, description="Primary recipients")
    subject: str = Field(..., description="Email subject (max 998 characters)")
    body: str = Field(..., description="Plain text email body")
    cc: list[str] = Field(default_factory=list, description="CC recipients")
    html_body: str | None = Field(
        default=None, description="Optional HTML alternative to body"
    )

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        cleaned = strip_header_injection(value).strip()
        if not cleaned:
            raise ValueError("subject must not be empty")
        if len(cleaned) > MAX_SUBJECT_LEN:
            raise ValueError(f"subject must be at most {MAX_SUBJECT_LEN} characters")
        return cleaned

    @field_validator("body")
    @classmethod
    def validate_body(cls, value: str) -> str:
        return _validate_doc_body(value)

    @field_validator("html_body")
    @classmethod
    def validate_html_body(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value.strip() == "":
            raise ValueError("html_body must not be empty when provided")
        size = len(value.encode("utf-8"))
        if size > MAX_BODY_BYTES:
            raise ValueError(
                f"html_body exceeds maximum size of {MAX_BODY_BYTES} bytes ({size} bytes)"
            )
        return value

    @field_validator("to", "cc", mode="before")
    @classmethod
    def coerce_list(cls, value: object) -> object:
        if value is None:
            return []
        return value

    @field_validator("to", "cc")
    @classmethod
    def validate_addresses(cls, value: list[str]) -> list[str]:
        return [normalize_email(addr) for addr in value]

    @model_validator(mode="after")
    def validate_recipient_caps(self) -> DraftEmailInput:
        if not self.to:
            raise ValueError("to must contain at least one email address")
        total = len(self.to) + len(self.cc)
        if total > MAX_RECIPIENTS:
            raise ValueError(
                f"at most {MAX_RECIPIENTS} recipients allowed across to/cc (got {total})"
            )
        return self

    def all_recipients(self) -> list[str]:
        return [*self.to, *self.cc]


def _parse(model: type[BaseModel], data: dict) -> BaseModel:
    try:
        return model.model_validate(data)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(str(exc)) from exc


def parse_create_doc_input(data: dict) -> CreateDocInput:
    return _parse(CreateDocInput, data)  # type: ignore[return-value]


def parse_replace_doc_input(data: dict) -> ReplaceDocInput:
    return _parse(ReplaceDocInput, data)  # type: ignore[return-value]


def parse_draft_email_input(data: dict) -> DraftEmailInput:
    return _parse(DraftEmailInput, data)  # type: ignore[return-value]
