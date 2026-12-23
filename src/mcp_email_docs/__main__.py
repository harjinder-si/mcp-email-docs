"""CLI entry: serve | auth."""

from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-email-docs",
        description="MCP server for Gmail send and Google Docs append.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="store_true",
        help="Print version and exit",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="Start the MCP server (stdio by default)")
    sub.add_parser("auth", help="Run Google OAuth and store a refresh token")

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        from mcp_email_docs import __version__

        print(__version__, file=sys.stdout)
        return

    # Default to serve when no subcommand (convenient for MCP client configs)
    command = args.command or "serve"

    if command == "serve":
        from mcp_email_docs.config import ConfigError, load_settings
        from mcp_email_docs.server import run_server

        try:
            settings = load_settings()
        except ConfigError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc

        run_server(settings)
        return

    if command == "auth":
        from mcp_email_docs.auth import run_auth_cli
        from mcp_email_docs.config import ConfigError, load_settings

        try:
            settings = load_settings()
        except ConfigError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc

        raise SystemExit(run_auth_cli(settings))

    parser.print_help()
    raise SystemExit(2)


if __name__ == "__main__":
    main()
