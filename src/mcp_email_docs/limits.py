"""Operational limits — send rate limiting (in-process, best-effort)."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

from mcp_email_docs.errors import RateLimitError

# v1 defaults from architecture / problem statement
DEFAULT_MAX_SENDS_PER_HOUR = 30
DEFAULT_WINDOW_SECONDS = 3600.0


class SendRateLimiter:
    """Sliding-window limiter for live Gmail sends (not dry-runs).

    Counters are per-process only — multiple server processes do not share state.
    """

    def __init__(
        self,
        *,
        max_sends: int = DEFAULT_MAX_SENDS_PER_HOUR,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_sends = max_sends
        self.window_seconds = window_seconds
        self._time = time_fn
        self._events: deque[float] = deque()
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._events and self._events[0] < cutoff:
            self._events.popleft()

    def current_count(self) -> int:
        with self._lock:
            self._prune(self._time())
            return len(self._events)

    def check(self) -> None:
        """Raise RateLimitError if another send is not allowed."""
        with self._lock:
            now = self._time()
            self._prune(now)
            if len(self._events) >= self.max_sends:
                raise RateLimitError(
                    f"Send rate limit exceeded ({self.max_sends} per "
                    f"{int(self.window_seconds)}s). Try again later."
                )

    def record_send(self) -> None:
        """Record a successful live send."""
        with self._lock:
            now = self._time()
            self._prune(now)
            self._events.append(now)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


# Process-wide limiter used by send_email
send_rate_limiter = SendRateLimiter()


def check_send_rate_limit(limiter: SendRateLimiter | None = None) -> None:
    (limiter or send_rate_limiter).check()


def record_successful_send(limiter: SendRateLimiter | None = None) -> None:
    (limiter or send_rate_limiter).record_send()
