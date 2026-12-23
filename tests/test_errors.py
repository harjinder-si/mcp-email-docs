"""Error taxonomy mapping."""

from __future__ import annotations

from googleapiclient.errors import HttpError
from httplib2 import Response

from mcp_email_docs.auth import AuthError
from mcp_email_docs.errors import (
    ErrorKind,
    RateLimitError,
    ToolError,
    client_error_message,
    map_http_error,
    to_tool_error,
)
from mcp_email_docs.validation import ValidationError


def _http(status: str) -> HttpError:
    return HttpError(Response({"status": status}), b'{"error":{"message":"x"}}')


def test_validation_maps() -> None:
    err = to_tool_error(ValidationError("bad email"))
    assert err.kind == ErrorKind.VALIDATION
    assert "bad email" in err.message


def test_auth_maps() -> None:
    err = to_tool_error(AuthError("run auth"))
    assert err.kind == ErrorKind.AUTH


def test_rate_limit_passthrough() -> None:
    err = to_tool_error(RateLimitError("too many"))
    assert err.kind == ErrorKind.RATE_LIMITED


def test_http_404_docs() -> None:
    err = map_http_error(_http("404"), service="docs", document_id="doc123")
    assert err.kind == ErrorKind.NOT_FOUND
    assert "doc123" in err.message


def test_http_403_permission() -> None:
    err = map_http_error(_http("403"), service="gmail")
    assert err.kind == ErrorKind.PERMISSION_DENIED


def test_http_429_rate() -> None:
    err = map_http_error(_http("429"), service="gmail")
    assert err.kind == ErrorKind.RATE_LIMITED


def test_http_503_upstream() -> None:
    err = map_http_error(_http("503"), service="docs")
    assert err.kind == ErrorKind.UPSTREAM


def test_client_error_message_has_kind_prefix() -> None:
    msg = client_error_message(ValidationError("nope"))
    assert msg.startswith("validation_error:")
    assert "nope" in msg


def test_unexpected_hides_details() -> None:
    err = to_tool_error(RuntimeError("secret token=abc path=/home/user"))
    assert err.kind == ErrorKind.UPSTREAM
    assert "secret" not in err.message
    assert "token=abc" not in err.message


def test_tool_error_passthrough() -> None:
    original = ToolError("x", ErrorKind.NOT_FOUND)
    assert to_tool_error(original) is original
