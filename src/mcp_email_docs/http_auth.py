"""HTTP bearer-token middleware for Streamable HTTP transport."""

from __future__ import annotations

import secrets

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send


class BearerTokenMiddleware:
    """Require ``Authorization: Bearer <token>`` when an expected token is set.

    When ``expected_token`` is None (loopback HTTP without ``MCP_AUTH_TOKEN``),
    requests are passed through without an auth check.
    """

    def __init__(self, app: ASGIApp, expected_token: str | None) -> None:
        self.app = app
        self.expected_token = (expected_token or "").strip() or None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.expected_token is None:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        auth = headers.get("authorization")
        if not auth or not auth.lower().startswith("bearer "):
            await self._unauthorized(scope, receive, send)
            return

        provided = auth[7:].strip()
        if not provided or not secrets.compare_digest(provided, self.expected_token):
            await self._unauthorized(scope, receive, send)
            return

        await self.app(scope, receive, send)

    async def _unauthorized(self, scope: Scope, receive: Receive, send: Send) -> None:
        response: Response = JSONResponse(
            {"error": "unauthorized", "error_description": "Valid bearer token required"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)
