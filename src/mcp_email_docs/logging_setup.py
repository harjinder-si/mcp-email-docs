"""Logging configuration — never write to stdout (stdio MCP safety)."""

from __future__ import annotations

import logging
import re
import sys

# Patterns that must never appear in log output at any level we control
_REDACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(bearer\s+)\S+"),
    re.compile(r"(?i)(authorization\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(refresh_token\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(access_token\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(client_secret\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(mcp_auth_token\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(google_token_json\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)\S+"),
)


class RedactingFilter(logging.Filter):
    """Redact secrets from log records (CF-08)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        redacted = redact_secrets(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def redact_secrets(text: str) -> str:
    """Replace credential-like substrings with a placeholder."""
    out = text
    for pattern in _REDACT_PATTERNS:
        out = pattern.sub(r"\1[REDACTED]", out)
    return out


def setup_logging(level: int = logging.INFO) -> None:
    """Configure root logging to stderr only.

    MCP stdio transport uses stdout for JSON-RPC. Any log or print to stdout
    corrupts the protocol.

    At INFO and below, application code must not log email bodies, full
    recipient lists, or tokens — use counts/lengths instead. This filter
    additionally redacts common secret patterns if they appear.
    """
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)

    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    root.addHandler(handler)

    # Keep noisy libraries quieter by default
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("googleapiclient.discovery_cache").setLevel(logging.ERROR)
