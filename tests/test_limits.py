"""Send rate limiter (SE-L06–07, SE-L10)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from mcp_email_docs.config import Settings
from mcp_email_docs.errors import RateLimitError
from mcp_email_docs.gmail_tool import send_email
from mcp_email_docs.limits import SendRateLimiter
from mcp_email_docs.validation import ValidationError


def test_rate_limit_blocks_after_max() -> None:
    clock = {"t": 0.0}

    def time_fn() -> float:
        return clock["t"]

    limiter = SendRateLimiter(max_sends=3, window_seconds=3600, time_fn=time_fn)
    for _ in range(3):
        limiter.check()
        limiter.record_send()
    with pytest.raises(RateLimitError, match="rate limit"):
        limiter.check()


def test_rate_limit_window_slides() -> None:
    clock = {"t": 0.0}

    def time_fn() -> float:
        return clock["t"]

    limiter = SendRateLimiter(max_sends=2, window_seconds=100, time_fn=time_fn)
    limiter.record_send()
    clock["t"] = 50
    limiter.record_send()
    with pytest.raises(RateLimitError):
        limiter.check()
    clock["t"] = 101
    limiter.check()  # oldest pruned


def test_validation_failure_does_not_record(tmp_path: Path) -> None:
    limiter = SendRateLimiter(max_sends=1, window_seconds=3600)
    settings = Settings(dry_run=False, google_token_file=tmp_path / "t.json")
    with pytest.raises(ValidationError):
        send_email(
            {"to": ["bad"], "subject": "x", "body": "y"},
            settings=settings,
            gmail_service=MagicMock(),
            rate_limiter=limiter,
        )
    assert limiter.current_count() == 0


def test_dry_run_does_not_count_toward_limit(tmp_path: Path) -> None:
    limiter = SendRateLimiter(max_sends=1, window_seconds=3600)
    settings = Settings(dry_run=True, google_token_file=tmp_path / "t.json")
    for _ in range(5):
        result = send_email(
            {"to": ["a@example.com"], "subject": "x", "body": "y"},
            settings=settings,
            gmail_service=MagicMock(),
            rate_limiter=limiter,
        )
        assert result["status"] == "dry_run"
    assert limiter.current_count() == 0


def test_successful_send_records(tmp_path: Path) -> None:
    limiter = SendRateLimiter(max_sends=2, window_seconds=3600)
    mock = MagicMock()
    mock.users.return_value.messages.return_value.send.return_value.execute.return_value = {
        "id": "m1",
        "threadId": "t1",
    }
    settings = Settings(dry_run=False, google_token_file=tmp_path / "t.json")
    send_email(
        {"to": ["a@example.com"], "subject": "x", "body": "y"},
        settings=settings,
        gmail_service=mock,
        rate_limiter=limiter,
    )
    assert limiter.current_count() == 1
