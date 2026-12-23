"""Smoke test for examples/agent_client.py (E-AGENT-01 dry-run path)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "agent_client.py"


def test_agent_client_dry_run() -> None:
    env = os.environ.copy()
    env["DRY_RUN"] = "true"
    # Avoid picking up a restrictive allowlist from the developer shell
    env.pop("ALLOWED_RECIPIENT_DOMAINS", None)

    result = subprocess.run(
        [sys.executable, str(EXAMPLE)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    out = result.stdout
    assert "send_email" in out and "append_to_google_doc" in out
    assert '"status": "dry_run"' in out or '"status":"dry_run"' in out
