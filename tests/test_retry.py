"""Retry helper — 429/5xx with backoff, max 3 attempts."""

from __future__ import annotations

from googleapiclient.errors import HttpError
from httplib2 import Response

import pytest

from mcp_email_docs.retry import call_with_retry


def _http(status: str) -> HttpError:
    return HttpError(Response({"status": status}), b"{}")


def test_succeeds_first_try() -> None:
    assert call_with_retry(lambda: 42, sleep=lambda _d: None) == 42


def test_retries_503_then_success() -> None:
    sleeps: list[float] = []
    state = {"n": 0}

    def flaky() -> str:
        state["n"] += 1
        if state["n"] < 3:
            raise _http("503")
        return "ok"

    result = call_with_retry(
        flaky,
        sleep=sleeps.append,
        jitter=False,
        rng=lambda: 0.5,
    )
    assert result == "ok"
    assert state["n"] == 3
    assert sleeps == [0.5, 1.0]


def test_gives_up_after_max_attempts() -> None:
    sleeps: list[float] = []

    def always_429() -> None:
        raise _http("429")

    with pytest.raises(HttpError):
        call_with_retry(
            always_429,
            max_attempts=3,
            sleep=sleeps.append,
            jitter=False,
        )
    assert len(sleeps) == 2  # after attempt 1 and 2


def test_no_retry_on_400() -> None:
    sleeps: list[float] = []
    calls = {"n": 0}

    def bad_request() -> None:
        calls["n"] += 1
        raise _http("400")

    with pytest.raises(HttpError):
        call_with_retry(bad_request, sleep=sleeps.append)
    assert calls["n"] == 1
    assert sleeps == []


def test_retries_timeout() -> None:
    state = {"n": 0}

    def flaky() -> int:
        state["n"] += 1
        if state["n"] == 1:
            raise TimeoutError("slow")
        return 1

    assert call_with_retry(flaky, sleep=lambda _d: None, jitter=False) == 1
