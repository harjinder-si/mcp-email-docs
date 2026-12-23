# Problem Statement: Email + Google Docs MCP Server

## 1. Goal

Build a **Model Context Protocol (MCP) server** that exposes exactly **two tools** to any MCP-compatible AI client:

1. `send_email` — send an email through the user's Gmail account.
2. `append_to_google_doc` — append text to the end of an existing Google Doc.

The server must be **client-agnostic**. The same server should work with Cursor, Antigravity, Claude (Desktop / Code / web connectors), ChatGPT/GPT-based clients that support MCP, and a custom AI agent built with any MCP client SDK. No client-specific code is allowed in the server.

## 2. Why

AI agents can reason and draft, but they cannot act on the user's accounts without a tool layer. MCP is the open standard for that layer. Building one server against the standard means every agent gets the same two capabilities with zero per-client integration work.

## 3. Scope

### In scope
- MCP server implementing the two tools above.
- Two transports: **stdio** (local clients such as Cursor, Claude Desktop, Claude Code, Antigravity) and **Streamable HTTP** (remote clients and custom agents).
- Google OAuth 2.0 authentication with persisted, auto-refreshing tokens.
- Input validation, structured errors, logging, and a dry-run mode.
- README with setup and per-client configuration snippets.
- Automated tests.

### Out of scope (for v1)
- Reading email, searching inbox, attachments.
- Creating, deleting, or reading Google Docs; formatting beyond plain text.
- Multi-user / multi-tenant hosting (v1 serves one Google account).
- A UI.

## 4. Recommended Tech Stack

| Concern | Choice |
|---|---|
| Language | Python 3.11+ (TypeScript with `@modelcontextprotocol/sdk` is an acceptable alternative) |
| MCP SDK | Official MCP Python SDK (`mcp`, using `FastMCP`) |
| Google APIs | `google-api-python-client`, `google-auth-oauthlib`, `google-auth-httplib2` |
| Config | Environment variables + `.env` (via `python-dotenv`) |
| Validation | Pydantic models for tool inputs |
| Tests | `pytest`, with Google API calls mocked |
| Packaging | `pyproject.toml`, runnable via `uvx` or `python -m` |

## 5. Tool Specifications

### 5.1 `send_email`

Sends an email from the authenticated Gmail account.

**Input**

| Field | Type | Required | Notes |
|---|---|---|---|
| `to` | `string[]` | yes | At least one valid email address |
| `subject` | `string` | yes | Max 998 characters |
| `body` | `string` | yes | Plain text by default |
| `cc` | `string[]` | no | |
| `bcc` | `string[]` | no | |
| `is_html` | `boolean` | no | Default `false`. If `true`, `body` is sent as HTML |
| `reply_to` | `string` | no | |

**Output**
```json
{
  "status": "sent",
  "message_id": "…",
  "thread_id": "…"
}
```

**Implementation notes**
- Build a MIME message (`email.message.EmailMessage`), base64url-encode it, and call Gmail API `users.messages.send` with `userId="me"`.
- Required OAuth scope: `https://www.googleapis.com/auth/gmail.send` (least privilege; do not request broader Gmail scopes).
- In dry-run mode (`DRY_RUN=true`) validate and return what *would* be sent without calling the API.

### 5.2 `append_to_google_doc`

Appends text to the end of an existing Google Doc.

**Input**

| Field | Type | Required | Notes |
|---|---|---|---|
| `document` | `string` | yes | Document ID **or** full Google Docs URL (server extracts the ID) |
| `text` | `string` | yes | Text to append |
| `newline_before` | `boolean` | no | Default `true`. Insert a line break before the text so it starts on a new line |

**Output**
```json
{
  "status": "appended",
  "document_id": "…",
  "characters_appended": 123,
  "document_url": "https://docs.google.com/document/d/…/edit"
}
```

**Implementation notes**
- Use Docs API `documents.batchUpdate` with an `insertText` request and `endOfSegmentLocation` (empty `segmentId`) so the text lands at the end of the body without needing to compute indexes.
- Required OAuth scope: `https://www.googleapis.com/auth/documents`.
- Return a clear error if the doc does not exist or the authenticated account lacks edit access.

### 5.3 Tool descriptions matter

Each tool's `description` and each parameter's description are what the AI model reads to decide when and how to call it. Write them clearly, e.g. *"Send an email from the user's Gmail account. Use only when the user explicitly asks to send an email."*

## 6. Authentication & Configuration

- Use a Google Cloud project with the **Gmail API** and **Google Docs API** enabled and an **OAuth client ID (Desktop app)**.
- First run opens a browser consent flow; the refresh token is stored locally (e.g. `token.json`, file mode `600`) and reused and refreshed automatically afterwards.
- Provide a one-time `auth` command (e.g. `python -m mcp_email_docs auth`) so authentication is separate from serving.

**Environment variables**

| Variable | Purpose | Default |
|---|---|---|
| `GOOGLE_CLIENT_SECRET_FILE` | Path to OAuth client JSON | `./credentials.json` |
| `GOOGLE_TOKEN_FILE` | Path to stored token | `./token.json` |
| `MCP_TRANSPORT` | `stdio` or `http` | `stdio` |
| `MCP_HOST` / `MCP_PORT` | HTTP bind address | `127.0.0.1` / `8000` |
| `MCP_AUTH_TOKEN` | Bearer token required for HTTP transport | none (HTTP refuses to start without it unless bound to localhost) |
| `ALLOWED_RECIPIENT_DOMAINS` | Optional comma-separated allowlist | empty (allow all) |
| `DRY_RUN` | Do not actually send / write | `false` |

## 7. Compatibility Requirements

The server must work, unchanged, with:

| Client | How it connects |
|---|---|
| **Cursor** | stdio via `.cursor/mcp.json` |
| **Antigravity** | stdio via its MCP server configuration |
| **Claude Desktop** | stdio via `claude_desktop_config.json` |
| **Claude Code** | `claude mcp add` (stdio or HTTP) |
| **ChatGPT / GPT-based clients** | Remote Streamable HTTP endpoint over HTTPS (client support varies; verify current docs) |
| **Custom AI agent** | Any MCP client SDK, over stdio or Streamable HTTP |

Example stdio config (Cursor / Claude Desktop style):
```json
{
  "mcpServers": {
    "email-docs": {
      "command": "uvx",
      "args": ["--from", "/absolute/path/to/project", "mcp-email-docs"],
      "env": {
        "GOOGLE_CLIENT_SECRET_FILE": "/absolute/path/credentials.json",
        "GOOGLE_TOKEN_FILE": "/absolute/path/token.json"
      }
    }
  }
}
```

The README must include a working config snippet for every client in the table above.

## 8. Security & Safety Requirements

1. **Least privilege scopes only** (`gmail.send`, `documents`).
2. **No secrets in the repo**: `credentials.json`, `token.json`, `.env` are git-ignored; ship a `.env.example`.
3. **stdio mode must never write logs to stdout** (it corrupts the protocol). Log to stderr or a file.
4. **HTTP mode**: bind to `127.0.0.1` by default, require a bearer token, validate the `Origin` header, and require HTTPS when exposed publicly.
5. **Never log** email bodies, recipients' full addresses, or tokens at INFO level.
6. **Guard against misuse**: max body size (e.g. 100 KB), max recipients per call (e.g. 20), simple rate limit (e.g. 30 sends/hour), optional recipient-domain allowlist.
7. **Human in the loop**: tool descriptions should tell the model to confirm with the user before sending; clients such as Cursor and Claude also prompt for tool approval. Do not disable that.
8. Treat all tool inputs as untrusted (the model may be relaying prompt-injected content). Validate email addresses and strip header-injection characters (`\r`, `\n`) from `subject` and addresses.

## 9. Error Handling

- Return MCP tool errors (`isError: true`) with a short, actionable message; never raw stack traces.
- Distinguish: validation error, auth expired / not authorized, not found, permission denied, quota / rate limited, upstream API failure.
- Retry transient Google API errors (HTTP 429/5xx) with exponential backoff, max 3 attempts.

## 10. Suggested Project Structure

```
mcp-email-docs/
├── pyproject.toml
├── README.md
├── problemStatement.md
├── .env.example
├── .gitignore
├── src/mcp_email_docs/
│   ├── __init__.py
│   ├── __main__.py        # CLI: serve | auth
│   ├── server.py          # FastMCP instance, tool registration, transport selection
│   ├── auth.py            # OAuth flow, token load/refresh
│   ├── gmail_tool.py      # send_email logic
│   ├── docs_tool.py       # append_to_google_doc logic
│   ├── config.py          # env parsing
│   └── validation.py      # Pydantic models, sanitizers
└── tests/
    ├── test_send_email.py
    ├── test_append_doc.py
    └── test_validation.py
```

## 11. Acceptance Criteria

- [ ] `tools/list` returns exactly two tools: `send_email` and `append_to_google_doc`, each with a complete JSON schema and description.
- [ ] `python -m mcp_email_docs auth` completes OAuth and stores a token; later runs need no browser.
- [ ] Calling `send_email` from Cursor delivers a real email to a test inbox.
- [ ] Calling `append_to_google_doc` from Claude adds text to the end of a test doc, accepting both a doc ID and a full URL.
- [ ] The same server works over stdio **and** Streamable HTTP, verified with the MCP Inspector (`npx @modelcontextprotocol/inspector`).
- [ ] A small custom agent script using an MCP client SDK can list and call both tools.
- [ ] `DRY_RUN=true` performs no external side effects.
- [ ] Invalid input (bad email, empty text, malformed doc URL) returns a clear tool error, not a crash.
- [ ] HTTP mode rejects requests with a missing or wrong bearer token.
- [ ] Unit tests pass with Google API calls mocked; no secrets are committed.

## 12. Suggested Build Order (for Cursor / Antigravity / Claude)

1. Scaffold the project and dependencies; create an empty FastMCP server over stdio and verify it in MCP Inspector.
2. Implement `auth.py` and the `auth` CLI command.
3. Implement and test `send_email` (start with `DRY_RUN`, then a real send to yourself).
4. Implement and test `append_to_google_doc` against a throwaway doc.
5. Add validation, limits, error mapping, and logging.
6. Add the Streamable HTTP transport with bearer-token auth.
7. Write the README with per-client configs; test in Cursor, Claude, and your own agent.
8. Add tests and finalize.

## 13. Future Extensions (not v1)

- Gmail: create drafts instead of sending, attachments, reply in thread.
- Docs: create doc, replace text, insert at a heading.
- Multi-account support and per-user OAuth for a hosted deployment.
- MCP resources/prompts (e.g. a reusable "send meeting summary" prompt).