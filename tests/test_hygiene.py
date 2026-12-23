"""Secrets hygiene and package metadata (Phase 8 / SEC-04)."""

from __future__ import annotations

import re
from pathlib import Path

import mcp_email_docs
from mcp_email_docs import __version__

ROOT = Path(__file__).resolve().parents[1]

SECRET_BASENAMES = ("credentials.json", "token.json", ".env")


def test_gitignore_covers_secrets() -> None:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = {
        line.strip()
        for line in gitignore.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for name in SECRET_BASENAMES:
        assert name in lines, f"{name} must be listed in .gitignore"


def test_railwayignore_covers_secrets() -> None:
    railwayignore = (ROOT / ".railwayignore").read_text(encoding="utf-8")
    lines = {
        line.strip()
        for line in railwayignore.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for name in SECRET_BASENAMES:
        assert name in lines, f"{name} must be listed in .railwayignore"


def test_env_example_has_no_real_secrets() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    # Placeholder comments only — no assigned auth token / private material
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        assert "BEGIN PRIVATE KEY" not in stripped
        if stripped.startswith("MCP_AUTH_TOKEN="):
            value = stripped.split("=", 1)[1].strip().strip("\"'")
            assert value == "" or value.lower() in {"changeme", "your-token-here"}


def test_source_tree_has_no_committed_secret_files() -> None:
    """Ensure secret filenames are not tracked under src/tests/docs/examples."""
    tracked_roots = [ROOT / "src", ROOT / "tests", ROOT / "docs", ROOT / "examples"]
    found: list[Path] = []
    for base in tracked_roots:
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.name in SECRET_BASENAMES:
                found.append(path)
    assert found == [], f"Secret files must not live under package trees: {found}"


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__), __version__


def test_package_version_matches_pyproject() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    assert match is not None
    assert match.group(1) == __version__
    assert mcp_email_docs.__version__ == __version__
