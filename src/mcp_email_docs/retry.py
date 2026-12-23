"""Retry helper for transient Google API failures."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

from mcp_email_docs.errors import is_retryable_http_error

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = (0.5, 1.0, 2.0)


def call_with_retry(
    fn: Callable[[], T],
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_seconds: tuple[float, ...] = DEFAULT_BACKOFF_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    jitter: bool = True,
    rng: Callable[[], float] = random.random,
    retryable: Callable[[BaseException], bool] = is_retryable_http_error,
) -> T:
    """Call ``fn`` up to ``max_attempts`` times with exponential backoff.

    Retries on HTTP 429/5xx and common network errors. Non-retryable errors
    propagate immediately.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")

    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt >= max_attempts or not retryable(exc):
                raise
            delay_idx = min(attempt - 1, len(backoff_seconds) - 1)
            delay = backoff_seconds[delay_idx]
            if jitter:
                delay = delay * (0.5 + rng())  # 50%–150% of base
            logger.warning(
                "Retryable upstream error (attempt %d/%d); sleeping %.2fs: %s",
                attempt,
                max_attempts,
                delay,
                exc.__class__.__name__,
            )
            sleep(delay)

    assert last_exc is not None
    raise last_exc
