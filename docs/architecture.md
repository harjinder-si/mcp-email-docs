# Architecture: Email + Google Docs MCP Server

## 1. Overview

This document defines the architecture for **mcp-email-docs**, a client-agnostic [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that exposes two tools:

| Tool | Purpose | Google API |
|---|---|---|
| `send_email` | Send email from the user's Gmail | Gmail API `users.messages.send` |
| `append_to_google_doc` | Append plain text to an existing Google Doc | Docs API `documents.batchUpdate` |

The server is a thin, standards-compliant tool layer between any MCP client (Cursor, Claude Desktop/Code, Antigravity, ChatGPT connectors, custom agents) and a single Google account. No client-specific logic lives in the server.

```
┌─────────────────────────────────────────────────────────────────┐
│                     MCP Clients (any)                            │
│  Cursor · Claude · Antigravity · ChatGPT · Custom Agent SDK      │
└───────────────────────────┬─────────────────────────────────────┘
                            │
              ┌─────────────┴─────────────┐
              │  Transport (one active)    │
              │  • stdio                   │
              │  • Streamable HTTP         │
              └─────────────┬─────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────────┐
│                    mcp-email-docs Server                         │
│  ┌─────────────┐  ┌──────────────┐  ┌─────────────────────────┐ │
│  │ FastMCP     │  │ Validation   │  │ Auth (OAuth + tokens)   │ │
│  │ tools/list  │──│ Pydantic     │──│ google-auth-oauthlib    │ │
│  │ tools/call  │  │ sanitizers   │  │ token.json refresh      │ │
│  └──────┬──────┘  └──────────────┘  └───────────┬─────────────┘ │
│         │                                       │               │
│  ┌──────▼──────────────┐           ┌────────────▼─────────────┐ │
│  │ gmail_tool          │           │ docs_tool                │ │
│  │ MIME + send         │           │ URL/ID parse + insertText│ │
│  └──────────┬──────────┘           └────────────┬─────────────┘ │
└─────────────┼───────────────────────────────────┼───────────────┘
              │                                   │
              ▼                                   ▼
     ┌────────────────┐                  ┌────────────────┐
     │   Gmail API    │                  │  Docs API      │
     └────────────────┘                  └────────────────┘
```

---

## 2. Design Principles

| Principle | Implication |
|---|---|
| **Client-agnostic** | Speak only MCP. No Cursor/Claude/ChatGPT branching. |
| **Least privilege** | Scopes: `gmail.send` and `documents` only. |
| **Fail closed** | Invalid input → tool error; HTTP without token (non-localhost) → refuse start; dry-run never hits Google. |
| **stdio-safe I/O** | Protocol on stdout; logs only to stderr or a file. |
| **Separation of concerns** | Auth, validation, tools, transport, and config are separate modules. |
| **Human in the loop** | Tool descriptions require user confirmation; never disable client approval UX. |
| **Untrusted inputs** | Treat model-supplied args as potentially prompt-injected; validate and sanitize. |

---

## 3. System Context

### 3.1 Actors

| Actor | Role |
|---|---|
| End user | Approves tool calls in the client; owns the Google account |
| MCP client | Discovers tools via `tools/list`, invokes via `tools/call` |
| mcp-email-docs | Validates, authenticates, calls Google APIs, returns structured results |
| Google OAuth / APIs | Identity + Gmail + Docs |

### 3.2 Deployment modes

| Mode | Transport | Typical use |
|---|---|---|
| Local process | stdio | Cursor, Claude Desktop, Antigravity, Claude Code |
| Local/remote HTTP | Streamable HTTP | Custom agents, remote connectors, MCP Inspector over HTTP |

v1 is **single-user / single Google account** per process. Multi-tenant hosting is out of scope.

---

## 4. Component Architecture

### 4.1 Module map

```
src/mcp_email_docs/
├── __init__.py          # Package version
├── __main__.py          # CLI entry: serve | auth
├── server.py            # FastMCP app, tool registration, transport boot
├── auth.py              # OAuth consent, token load/refresh, credentials factory
├── gmail_tool.py        # send_email implementation
├── docs_tool.py         # append_to_google_doc implementation
├── config.py            # Env loading, typed settings
├── validation.py        # Pydantic models, email/doc sanitizers
├── errors.py            # Typed error taxonomy → MCP tool errors
├── limits.py            # Rate limit, size/recipient caps
└── logging_setup.py     # stderr/file logging; never stdout in stdio mode
```

Supporting root files: `pyproject.toml`, `.env.example`, `.gitignore`, `README.md`, `tests/`.

### 4.2 Responsibility matrix

| Module | Owns | Does not own |
|---|---|---|
| `__main__.py` | CLI parsing (`serve`, `auth`), exit codes | Tool business logic |
| `server.py` | FastMCP instance, wiring tools → handlers, choosing transport | Google API details |
| `auth.py` | Desktop OAuth flow, token persistence (`600`), refresh | Tool I/O schemas |
| `gmail_tool.py` | MIME build, base64url, `messages.send`, dry-run payload | MCP protocol framing |
| `docs_tool.py` | Doc ID extraction, `batchUpdate` insertText, dry-run | Auth UI |
| `config.py` | Env → settings object, defaults, HTTP safety checks at boot | Runtime token refresh |
| `validation.py` | Pydantic models, header-injection stripping, URL/ID parse | Retries |
| `errors.py` | Map exceptions → short actionable MCP errors | Logging sinks |
| `limits.py` | Max body, max recipients, send rate window | Allowlist persistence |
| `logging_setup.py` | Logger config for stdio vs HTTP | Application decisions |

### 4.3 Layering

```
┌──────────────────────────────────────────┐
│ Presentation / Protocol                  │  FastMCP tools/list + tools/call
├──────────────────────────────────────────┤
│ Application                              │  Tool handlers, dry-run, limits
├──────────────────────────────────────────┤
│ Domain validation                        │  Pydantic + sanitizers
├──────────────────────────────────────────┤
│ Infrastructure                           │  Auth, Google clients, logging
└──────────────────────────────────────────┘
```

Handlers call down; infrastructure never imports FastMCP tool definitions. That keeps unit tests able to exercise `gmail_tool` / `docs_tool` without a live MCP session.

---

## 5. MCP Surface

### 5.1 Tools (exactly two)

#### `send_email`

- **When to use (description intent):** Only when the user explicitly asks to send an email; confirm recipients/subject before calling.
- **Input schema:** Pydantic model → JSON Schema for MCP.
- **Side effect:** Gmail send (unless `DRY_RUN=true`).
- **Success payload:** `{ status, message_id, thread_id }`.

#### `append_to_google_doc`

- **When to use:** Only when the user asks to add text to a specific Google Doc.
- **Input:** Document ID or Docs URL; text; optional `newline_before` (default `true`).
- **Side effect:** Docs `insertText` at end of body segment.
- **Success payload:** `{ status, document_id, characters_appended, document_url }`.

No resources or prompts in v1.

### 5.2 Protocol operations used

| MCP method | Behavior |
|---|---|
| `initialize` | Advertise server name/version/capabilities |
| `tools/list` | Return both tools with full schemas + descriptions |
| `tools/call` | Validate → authorize → execute → structured content or `isError` |

---

## 6. Transport Architecture

### 6.1 Selection

```
MCP_TRANSPORT=stdio|http  (default: stdio)
```

Boot path in `server.py`:

1. Load `config`.
2. Configure logging for the chosen transport.
3. Register tools on the FastMCP instance.
4. Run:
   - **stdio** — process stdin/stdout MCP framing; parent is the client.
   - **http** — Streamable HTTP on `MCP_HOST`:`MCP_PORT`.

### 6.2 stdio

```
Client process ──spawn──► python -m mcp_email_docs serve
                │                 │
                │ stdin/stdout    │ stderr → logs only
                │ MCP JSON-RPC    │
```

Constraints:

- Never print banners, debug, or logs to **stdout**.
- Credentials paths come from env injected by the client config (`mcp.json`, etc.).

### 6.3 Streamable HTTP

```
Client ──HTTPS/HTTP──► FastMCP HTTP endpoint
         Authorization: Bearer <MCP_AUTH_TOKEN>
         Origin validation
```

Boot safety rules:

| Condition | Behavior |
|---|---|
| Bind is loopback (`127.0.0.1` / `::1`) | Allow start; bearer token still recommended |
| Bind is non-loopback and `MCP_AUTH_TOKEN` unset | **Refuse to start** |
| Public exposure | Operators must terminate TLS (reverse proxy); document HTTPS requirement |
| Request missing/wrong bearer | Reject (401) before tool dispatch |
| Disallowed `Origin` | Reject |

HTTP mode shares the same tool handlers as stdio; only the session/transport adapter differs.

---

## 7. Authentication Architecture

### 7.1 Google Cloud prerequisites

- Project with **Gmail API** and **Google Docs API** enabled.
- OAuth client type: **Desktop app**.
- Client secrets file path: `GOOGLE_CLIENT_SECRET_FILE` (default `./credentials.json`).

### 7.2 Scopes (fixed)

```
https://www.googleapis.com/auth/gmail.send
https://www.googleapis.com/auth/documents
```

Do not request `gmail.modify`, `gmail.readonly`, Drive full access, etc.

### 7.3 Flows

#### One-time `auth` CLI

```
python -m mcp_email_docs auth
```

```
┌────────┐   open browser    ┌──────────────┐
│ auth   │ ────────────────► │ Google OAuth │
│ CLI    │ ◄── auth code ─── │ consent      │
└───┬────┘                   └──────────────┘
    │ write token.json (mode 0600)
    ▼
 refresh_token + access_token + expiry + scopes
```

Auth is intentionally **separate from serve** so headless stdio servers never block on a browser mid-session.

#### Runtime credential use

```
load token.json
  → if missing/invalid scopes → clear error: run `auth`
  → if access expired → refresh via google-auth
  → if refresh fails → tool error: re-auth required
  → build googleapiclient discovery clients (gmail, docs)
```

Token file path: `GOOGLE_TOKEN_FILE` (default `./token.json`). File permissions: `600` on Unix; on Windows, best-effort restrictive ACL / document the limitation.

### 7.4 Credential object lifetime

- Prefer a process-wide credentials holder with thread-safe refresh.
- Tools obtain an authorized HTTP client via `auth.get_credentials()` / `build_service(name, version)` — they never read `token.json` directly.

---

## 8. Tool Design Details

### 8.1 `send_email` pipeline

```
MCP args
  → SendEmailInput (Pydantic)
  → sanitize subject/addresses (strip \r\n)
  → validate emails; ≥1 `to`; caps on recipients & body size
  → optional ALLOWED_RECIPIENT_DOMAINS check
  → rate-limit check (e.g. 30/hour)
  → if DRY_RUN: return would-send summary (no API)
  → build EmailMessage (text/plain or text/html)
  → base64url encode raw MIME
  → users.messages.send(userId="me")
  → map response → { status: "sent", message_id, thread_id }
  → on failure: classify + retry policy (below)
```

MIME notes:

- Headers built only from validated fields.
- `reply_to` set when provided.
- HTML bodies only when `is_html=true`; default plain text.

### 8.2 `append_to_google_doc` pipeline

```
MCP args
  → AppendDocInput (Pydantic)
  → extract document_id from ID or URL
  → reject empty text; enforce max append size
  → if DRY_RUN: return would-append summary
  → optional newline prefix when newline_before
  → documents.batchUpdate:
        insertText + endOfSegmentLocation { }  # body end
  → { status: "appended", document_id, characters_appended, document_url }
```

URL parsing accepts standard Docs URLs (`/document/d/<ID>/…`) and raw IDs; malformed input → validation error, not a Google call.

### 8.3 Dry-run

When `DRY_RUN=true`:

- Full validation and limit checks still run.
- No Gmail/Docs API write calls.
- Responses use the same shape where possible, with clear dry-run indication in status or a dedicated field (e.g. `"status": "dry_run"` or `"dry_run": true` — pick one and document in README; prefer explicit `"status": "dry_run"` plus the would-be fields).

---

## 9. Validation & Safety Controls

### 9.1 Input models (`validation.py`)

| Model | Key rules |
|---|---|
| `SendEmailInput` | Non-empty `to`; email format; subject ≤ 998; body required; recipient count ≤ 20; body ≤ 100 KB |
| `AppendDocInput` | Non-empty `text`; resolvable `document`; text size cap aligned with body limit policy |

Sanitizers:

- Strip `\r` / `\n` from `subject` and address fields (header injection).
- Normalize/trim whitespace on emails.
- Extract doc ID with a strict regex; reject ambiguous strings.

### 9.2 Operational guards

| Guard | Default | Enforcement point |
|---|---|---|
| Max body / append size | 100 KB | validation |
| Max recipients per call | 20 (`to`+`cc`+`bcc`) | validation |
| Send rate limit | 30/hour | `limits.py` (in-memory per process) |
| Recipient domain allowlist | empty = allow all | validation after parse |
| Least-privilege scopes | fixed list | auth |

Rate limiting is best-effort in-process (sufficient for v1 single-user local server). Document that multiple processes do not share counters.

### 9.3 Logging redaction

At INFO and below, never log:

- Full email bodies
- Full recipient lists (log counts / hashed or domain-only if needed)
- Access/refresh tokens, `MCP_AUTH_TOKEN`, client secrets

Debug logging of payloads, if ever enabled, must be opt-in and documented as unsafe for production.

---

## 10. Error Handling & Resilience

### 10.1 Error taxonomy

| Kind | Typical cause | MCP response |
|---|---|---|
| `validation_error` | Bad email, empty text, bad doc URL | `isError: true`, actionable message |
| `auth_error` | No token, expired refresh, wrong scopes | Instruct to run `auth` |
| `not_found` | Doc ID does not exist | Clear not-found message |
| `permission_denied` | No edit access on doc / insufficient Google grant | Permission message |
| `rate_limited` | Local limit or Google 429 after retries | Retry-later message |
| `upstream_error` | Google 5xx / unexpected API errors | Generic failure + request id if available |

Never return raw stack traces to the client. Log stack traces to stderr/file at ERROR.

### 10.2 Retry policy (Google calls)

| Condition | Action |
|---|---|
| HTTP 429, 500, 502, 503, 504 | Exponential backoff, max **3** attempts |
| 401 after refresh attempt | Fail as `auth_error` |
| 400 / validation-like Google errors | No retry; map to validation/upstream |
| Network timeout | Retry within the same 3-attempt budget |

Backoff: e.g. `0.5s → 1s → 2s` with optional small jitter. Shared helper used by both tools.

### 10.3 Mapping layer

```
Exception / Google HttpError
        │
        ▼
errors.to_tool_error(exc) → (message, kind)
        │
        ▼
FastMCP / MCP tool result { isError: true, content: [{ type: "text", text: message }] }
```

---

## 11. Configuration Architecture

### 11.1 Sources (precedence)

1. Process environment (client `env` block or shell)
2. Optional `.env` via `python-dotenv` for local/dev
3. Hard-coded defaults in `config.py`

### 11.2 Settings

| Variable | Default | Notes |
|---|---|---|
| `GOOGLE_CLIENT_SECRET_FILE` | `./credentials.json` | Git-ignored |
| `GOOGLE_TOKEN_FILE` | `./token.json` | Git-ignored; mode 600 |
| `MCP_TRANSPORT` | `stdio` | `stdio` \| `http` |
| `MCP_HOST` | `127.0.0.1` | HTTP only |
| `MCP_PORT` | `8000` | HTTP only |
| `MCP_AUTH_TOKEN` | unset | Required if non-localhost bind |
| `ALLOWED_RECIPIENT_DOMAINS` | empty | Comma-separated |
| `DRY_RUN` | `false` | No external side effects when true |

`config.load_settings()` validates combinations at startup (e.g. HTTP bind + token rules) and fails fast with a stderr message.

### 11.3 Secrets hygiene

- `.gitignore`: `credentials.json`, `token.json`, `.env`, `__pycache__/`, venvs, etc.
- Ship `.env.example` with empty placeholders only.
- README documents Google Cloud setup without embedding secrets.

---

## 12. Runtime Sequences

### 12.1 Tool call (happy path)

```
Client                Server                 Auth              Google
  │ tools/call          │                      │                  │
  │────────────────────►│                      │                  │
  │                     │ validate + limits    │                  │
  │                     │ get_credentials ────►│                  │
  │                     │◄──── Credentials ────│                  │
  │                     │ API call ──────────────────────────────►│
  │                     │◄──────────────────────────── response ──│
  │◄──── structured ────│                      │                  │
```

### 12.2 First-time operator setup

```
1. Enable APIs + create Desktop OAuth client → credentials.json
2. python -m mcp_email_docs auth → token.json
3. Configure client (stdio json or HTTP URL + bearer)
4. Client starts server → tools/list → user invokes tools with approval
```

### 12.3 HTTP unauthorized

```
Client ──tools/call without/invalid Bearer──► HTTP layer
                                              → 401, no tool execution
```

---

## 13. Packaging & Entry Points

### 13.1 Distribution

- `pyproject.toml` with package `mcp-email-docs` (import name `mcp_email_docs`).
- Console script entry point, e.g. `mcp-email-docs = mcp_email_docs.__main__:main`.
- Runnable as:
  - `python -m mcp_email_docs …`
  - `uvx --from <path> mcp-email-docs …`

### 13.2 CLI

| Command | Behavior |
|---|---|
| `auth` | Interactive OAuth; write token; exit |
| `serve` | Start MCP server on configured transport (default command if desired) |

Suggested UX: `serve` is default when no subcommand is given, for drop-in MCP client configs that only specify the module/command.

### 13.3 Dependencies (core)

- `mcp` (FastMCP)
- `google-api-python-client`, `google-auth-oauthlib`, `google-auth-httplib2`
- `pydantic`, `python-dotenv`
- Dev: `pytest`, mocking libs as needed

Python **3.11+**.

---

## 14. Testing Architecture

### 14.1 Strategy

| Layer | What | Google APIs |
|---|---|---|
| Unit | validation, sanitizers, doc ID parse, error mapping, dry-run | Mocked / not called |
| Tool unit | `gmail_tool` / `docs_tool` with mocked discovery clients | Mocked |
| Config | HTTP refuse-without-token, defaults | N/A |
| Manual / acceptance | Real send + real append via Inspector / Cursor | Live (operator) |

### 14.2 Suggested test files

```
tests/
├── test_validation.py      # emails, headers, doc URLs, caps
├── test_send_email.py      # MIME shape, dry-run, mock send, errors
├── test_append_doc.py      # ID extract, dry-run, mock batchUpdate
├── test_auth.py            # token load/refresh paths (mocked)
├── test_limits.py          # rate limit behavior
└── test_config.py          # env parsing + HTTP safety
```

Fixtures provide fake credentials and `HttpError` variants (404, 403, 429).

### 14.3 Acceptance mapping

| Criterion | How verified |
|---|---|
| Exactly two tools with schemas | Inspector `tools/list` + unit assert |
| Auth CLI persists token | Manual once; unit for file write mode where possible |
| Real Gmail / Docs | Manual acceptance checklist |
| stdio + HTTP | MCP Inspector both transports |
| Custom agent | Small SDK script in README or `examples/` |
| Dry-run | Unit + manual |
| Bad input | Unit |
| HTTP bearer | Unit/integration against HTTP app |
| No secrets committed | `.gitignore` + CI grep optional |

---

## 15. Client Integration (server-side view)

The server does not embed client configs; the README does. Architecturally, every client is either:

1. **Subprocess + stdio** — client spawns our command with env for credential paths; or
2. **HTTP client** — client connects to our Streamable HTTP URL with bearer token.

No adapters, webhooks, or client detection in code.

---

## 16. Security Architecture Summary

```
┌─────────────────────────────────────────────────────────┐
│ Trust boundary: MCP client (model + user approval UX)   │
└────────────────────────────┬────────────────────────────┘
                             │ validated tool args only
┌────────────────────────────▼────────────────────────────┐
│ Server                                                  │
│  • Schema validation + sanitization                     │
│  • Domain allowlist / rate limits / size caps           │
│  • OAuth tokens on disk, never logged                   │
│  • Least-privilege Google scopes                        │
│  • stdio: no secrets on stdout                          │
│  • HTTP: bind + bearer + Origin (+ TLS at edge)         │
└────────────────────────────┬────────────────────────────┘
                             │ scoped API calls
┌────────────────────────────▼────────────────────────────┐
│ Google account (single user in v1)                      │
└─────────────────────────────────────────────────────────┘
```

Threat notes (v1 mitigations):

| Threat | Mitigation |
|---|---|
| Prompt injection → unwanted send | Confirmation-oriented tool descriptions; client approval; allowlist; rate limits |
| Header injection | Strip CR/LF on subject/addresses |
| Token theft from repo | Git-ignore; local file perms; no logging |
| Cross-user data leak | Single-account process; no multi-tenant state |
| Open HTTP tool endpoint | Localhost default; mandatory bearer off-localhost |

---

## 17. Observability

- Structured or at least consistent log format on stderr: timestamp, level, component, message.
- Log tool name, success/failure kind, latency; not sensitive payloads.
- Optional request correlation id per `tools/call` (UUID) for matching ERROR logs — useful in HTTP mode.

Metrics/tracing exporters are out of scope for v1.

---

## 18. Build Phases (architecture alignment)

| Phase | Deliverable | Architectural milestone |
|---|---|---|
| 1 | Scaffold + empty FastMCP stdio | Protocol shell proven in Inspector |
| 2 | `auth` + `auth.py` | Credential boundary established |
| 3 | `send_email` + dry-run | First real side-effect path |
| 4 | `append_to_google_doc` | Second API integration |
| 5 | Validation, limits, errors, logging | Safety layer complete |
| 6 | Streamable HTTP + bearer | Dual-transport parity |
| 7 | README client snippets | Compatibility evidence |
| 8 | pytest suite | Regression gate |

---

## 19. Non-Goals (v1) — Architectural Impact

| Out of scope | Consequence |
|---|---|
| Read email / attachments / drafts | No Gmail read scopes or MIME parsers for inbound |
| Create/delete/read docs; rich formatting | Only `insertText` at end of body |
| Multi-user hosting | One token file; no user session store |
| UI | CLI + MCP only |
| MCP resources/prompts | Tools-only capability advertisement |

Future extensions should add modules (e.g. `drafts_tool.py`) without breaking the two existing tool contracts.

---

## 20. Open Decisions / Defaults

| Topic | v1 default | Notes |
|---|---|---|
| Language | Python 3.11+ / FastMCP | TS alternative acceptable but this architecture assumes Python layout |
| Dry-run status field | `"status": "dry_run"` | Keep response fields otherwise parallel to success |
| Rate-limit storage | In-memory | Document multi-process caveat |
| Default CLI command | `serve` | Simplifies client configs |
| HTML email sanitization | None beyond size cap | Sender is the authenticated user; still validate structure lightly if practical |

---

## 21. Document Status

| Item | Value |
|---|---|
| Source of requirements | `docs/ProblemSteatement.md` |
| Version target | v1 |
| Last aligned | 2026-05-18 |

This architecture is the implementation blueprint: module boundaries, transports, auth, tool pipelines, safety controls, and test strategy for building the MCP server to the problem statement’s acceptance criteria.
