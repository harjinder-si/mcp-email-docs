#!/usr/bin/env python3
"""Minimal custom MCP client (eval E-AGENT-01).

Lists tools and calls both ``send_email`` and ``append_to_google_doc`` over stdio.
Defaults to ``DRY_RUN=true`` so Google is not contacted unless you opt in.

Usage (from repo root, with the package installed):

    python examples/agent_client.py
    python examples/agent_client.py --live   # real Google calls (requires auth)

Optional env (same as the server):

    GOOGLE_CLIENT_SECRET_FILE, GOOGLE_TOKEN_FILE, ALLOWED_RECIPIENT_DOMAINS
    AGENT_TO_EMAIL   — recipient for send_email (default: skip send if unset in --live)
    AGENT_DOC        — Google Doc ID or URL for append (default: skip append if unset in --live)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


def _server_env(*, dry_run: bool) -> dict[str, str]:
    env = os.environ.copy()
    env["MCP_TRANSPORT"] = "stdio"
    env["DRY_RUN"] = "true" if dry_run else "false"
    # Prefer absolute credential paths relative to the repo when unset
    env.setdefault(
        "GOOGLE_CLIENT_SECRET_FILE",
        str(ROOT / "credentials.json"),
    )
    env.setdefault("GOOGLE_TOKEN_FILE", str(ROOT / "token.json"))
    return env


async def run(*, dry_run: bool, to_email: str | None, document: str | None) -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_email_docs", "serve"],
        env=_server_env(dry_run=dry_run),
        cwd=str(ROOT),
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            listed = await session.list_tools()
            names = sorted(t.name for t in listed.tools)
            print("tools/list:", names)
            if not {"append_to_google_doc", "send_email"}.issubset(names):
                print("ERROR: expected send_email and append_to_google_doc", file=sys.stderr)
                return 1

            for tool in listed.tools:
                desc = (tool.description or "").strip().splitlines()[0][:120]
                print(f"  - {tool.name}: {desc}")

            # --- send_email ---
            send_to = to_email or "agent@example.com"
            send_result = await session.call_tool(
                "send_email",
                {
                    "to": [send_to],
                    "subject": "mcp-email-docs agent example",
                    "body": "Hello from examples/agent_client.py",
                },
            )
            print("send_email:", _format_tool_result(send_result))

            # --- append_to_google_doc ---
            doc = document or "https://docs.google.com/document/d/EXAMPLE_DOC_ID/edit"
            append_result = await session.call_tool(
                "append_to_google_doc",
                {
                    "document": doc,
                    "text": "Note from examples/agent_client.py",
                    "newline_before": True,
                },
            )
            print("append_to_google_doc:", _format_tool_result(append_result))

    return 0


def _format_tool_result(result: object) -> str:
    """Prefer structured/JSON content; fall back to text / error flag."""
    is_error = getattr(result, "isError", False)
    parts: list[str] = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
    body = " | ".join(parts) if parts else repr(result)
    if is_error:
        return f"ERROR {body}"
    try:
        parsed = json.loads(body)
        return json.dumps(parsed, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        return body


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Minimal MCP client for mcp-email-docs")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Disable DRY_RUN (real Gmail/Docs calls; requires prior `auth`)",
    )
    parser.add_argument(
        "--to",
        dest="to_email",
        default=os.getenv("AGENT_TO_EMAIL"),
        help="Recipient for send_email (or AGENT_TO_EMAIL)",
    )
    parser.add_argument(
        "--document",
        default=os.getenv("AGENT_DOC"),
        help="Google Doc ID or URL (or AGENT_DOC)",
    )
    args = parser.parse_args(argv)

    dry_run = not args.live
    if args.live:
        if not args.to_email:
            print("ERROR: --live requires --to or AGENT_TO_EMAIL", file=sys.stderr)
            raise SystemExit(2)
        if not args.document:
            print("ERROR: --live requires --document or AGENT_DOC", file=sys.stderr)
            raise SystemExit(2)

    mode = "live" if args.live else "dry-run"
    print(f"Connecting via stdio ({mode})…")
    raise SystemExit(
        asyncio.run(run(dry_run=dry_run, to_email=args.to_email, document=args.document))
    )


if __name__ == "__main__":
    main()
