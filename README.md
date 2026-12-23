# mcp-email-docs

Client-agnostic [MCP](https://modelcontextprotocol.io) server with these tools:

| Tool | Action |
|---|---|
| `send_email` | Send mail from the user's Gmail account |
| `create_gmail_draft` | Save a draft in Gmail, plain text or with an optional HTML version (never sends) |
| `append_to_google_doc` | Append plain text to an existing Google Doc (ID or URL) |
| `create_google_doc` | Create a Google Doc with a title and a plain-text or Markdown-subset body |
| `replace_google_doc_body` | Overwrite a Doc's whole body (plain or Markdown subset), keeping its ID and title |
| `get_google_doc` | Read a Doc's title and plain-text body |

Transports: **stdio** (local clients) and **Streamable HTTP** (remote / custom agents).

> **Status:** v1.0.0 — Phase 8 complete (tests, hygiene, evals automation).

---

## Requirements

- Python **3.11+**
- A Google Cloud project with **Gmail API** and **Google Docs API** enabled
- OAuth client ID of type **Desktop app** (`credentials.json`)

## Google Cloud setup (cold start)

1. Create (or pick) a project in [Google Cloud Console](https://console.cloud.google.com/).
2. Enable **Gmail API** and **Google Docs API**.
3. Configure the [OAuth consent screen](https://console.cloud.google.com/apis/credentials/consent) (External is fine for personal use; add yourself as a test user while in Testing).
4. Create credentials → **OAuth client ID** → application type **Desktop app**.
5. Download the JSON and save it as `credentials.json` in the project root (or set `GOOGLE_CLIENT_SECRET_FILE` to its absolute path).

Least-privilege scopes requested by this server:

- `https://www.googleapis.com/auth/gmail.send`
- `https://www.googleapis.com/auth/gmail.compose` (drafts)
- `https://www.googleapis.com/auth/documents`

A token issued before `gmail.compose` was added fails the scope check; re-run `auth`. On Railway, a stored token that lacks a required scope is replaced from `GOOGLE_TOKEN_JSON` at startup when that value has every scope.

## Install

```bash
pip install -e ".[dev]"
# or
uv sync
```

## Authenticate (one-time)

```bash
python -m mcp_email_docs auth
```

Opens a browser consent flow and writes `token.json` (mode `600` on Unix). Later `serve` runs reuse and refresh the token — no browser.

Use **absolute paths** for credential files in MCP client configs so the client's working directory does not matter.

## CLI

```bash
python -m mcp_email_docs --help
python -m mcp_email_docs auth      # OAuth → token.json
python -m mcp_email_docs serve     # MCP server (stdio by default)
```

Console script: `mcp-email-docs` (same subcommands). `serve` is the default when no subcommand is given.

## Configuration

Copy `.env.example` to `.env` for local shells, or set the same variables in your MCP client's `env` block.

| Variable | Default | Notes |
|---|---|---|
| `GOOGLE_CLIENT_SECRET_FILE` | `./credentials.json` | Desktop OAuth client JSON |
| `GOOGLE_TOKEN_FILE` | `./token.json` | Stored refresh token |
| `MCP_TRANSPORT` | `stdio` | `stdio` or `http` |
| `MCP_HOST` / `MCP_PORT` | `127.0.0.1` / `8000` | HTTP only; `MCP_PORT` falls back to `PORT` (set by hosts like Railway) |
| `GOOGLE_TOKEN_JSON` | unset | Base64 (or raw JSON) of `token.json`; written to `GOOGLE_TOKEN_FILE` at startup only if that file doesn't exist. For hosts without a local disk you can edit |
| `MCP_AUTH_TOKEN` | unset | **Required** if HTTP binds to a non-loopback host |
| `MCP_ALLOWED_HOSTS` | loopback defaults | Optional Host allowlist (DNS-rebinding protection) |
| `MCP_ALLOWED_ORIGINS` | loopback defaults | Optional Origin allowlist (disallowed Origin → 403) |
| `ALLOWED_RECIPIENT_DOMAINS` | empty | Optional comma-separated recipient allowlist |
| `DRY_RUN` | `false` | Validate only; no Gmail send or Docs write |

### Safety

- Max body / append size: **100 KB**; max **20** recipients per `send_email`
- Optional `ALLOWED_RECIPIENT_DOMAINS` allowlist
- Live send rate limit: **30/hour per process** (dry-runs and validation failures do not count)
- Google API retries: up to 3 attempts on HTTP 429/5xx
- Tool errors return a short `kind: message` string (no stack traces to the client)
- Secrets redacted from logs; never log full bodies or recipient lists at INFO

### Security notes

1. **No secrets in git** — `credentials.json`, `token.json`, and `.env` are git-ignored; only `.env.example` is shipped.
2. **stdio** — logs go to **stderr** only (stdout is the MCP protocol).
3. **HTTP** — default bind is loopback; bearer token required off-localhost; Origin validated on loopback (and when you set allowlists). Terminate **TLS** at a reverse proxy for any public exposure.
4. **Human in the loop** — tool descriptions tell the model to confirm before sending; leave client tool-approval UX enabled (Cursor, Claude, etc.).
5. Treat all tool inputs as untrusted (prompt injection may reach the server through the model).

---

## Client configuration

Replace `/absolute/path/to/project` (and credential paths) with real absolute paths on your machine.

### Cursor

Create or edit `.cursor/mcp.json` in the project (or your user MCP config):

```json
{
  "mcpServers": {
    "email-docs": {
      "command": "uvx",
      "args": ["--from", "/absolute/path/to/project", "mcp-email-docs"],
      "env": {
        "GOOGLE_CLIENT_SECRET_FILE": "/absolute/path/to/credentials.json",
        "GOOGLE_TOKEN_FILE": "/absolute/path/to/token.json"
      }
    }
  }
}
```

Alternative without `uvx` (editable install on `PATH`):

```json
{
  "mcpServers": {
    "email-docs": {
      "command": "python",
      "args": ["-m", "mcp_email_docs", "serve"],
      "env": {
        "GOOGLE_CLIENT_SECRET_FILE": "/absolute/path/to/credentials.json",
        "GOOGLE_TOKEN_FILE": "/absolute/path/to/token.json"
      }
    }
  }
}
```

After reload, Cursor should show tools `send_email` and `append_to_google_doc` and prompt for approval on call.

### Antigravity

Use Antigravity's MCP server settings (stdio). Same shape as Cursor — command + args + `env` for credential paths:

```json
{
  "mcpServers": {
    "email-docs": {
      "command": "python",
      "args": ["-m", "mcp_email_docs", "serve"],
      "env": {
        "GOOGLE_CLIENT_SECRET_FILE": "/absolute/path/to/credentials.json",
        "GOOGLE_TOKEN_FILE": "/absolute/path/to/token.json"
      }
    }
  }
}
```

(If Antigravity uses a different top-level key than `mcpServers`, keep the same `command` / `args` / `env` values.)

### Claude Desktop

Edit Claude Desktop's config (`claude_desktop_config.json` — location varies by OS; Claude → Settings → Developer):

```json
{
  "mcpServers": {
    "email-docs": {
      "command": "uvx",
      "args": ["--from", "/absolute/path/to/project", "mcp-email-docs"],
      "env": {
        "GOOGLE_CLIENT_SECRET_FILE": "/absolute/path/to/credentials.json",
        "GOOGLE_TOKEN_FILE": "/absolute/path/to/token.json"
      }
    }
  }
}
```

Restart Claude Desktop after saving. Approve tool calls when prompted.

### Claude Code

stdio:

```bash
claude mcp add email-docs --env GOOGLE_CLIENT_SECRET_FILE=/absolute/path/to/credentials.json --env GOOGLE_TOKEN_FILE=/absolute/path/to/token.json -- python -m mcp_email_docs serve
```

Or with `uvx`:

```bash
claude mcp add email-docs --env GOOGLE_CLIENT_SECRET_FILE=/absolute/path/to/credentials.json --env GOOGLE_TOKEN_FILE=/absolute/path/to/token.json -- uvx --from /absolute/path/to/project mcp-email-docs
```

HTTP (server already listening with bearer):

```bash
claude mcp add --transport http email-docs http://127.0.0.1:8000/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

(Exact `claude mcp add` flags can vary by CLI version — run `claude mcp add --help` if needed.)

### ChatGPT / GPT-based clients (Streamable HTTP)

1. Run the server behind **HTTPS** (reverse proxy) with a strong `MCP_AUTH_TOKEN` and non-loopback bind only if you understand the exposure:

```bash
export MCP_TRANSPORT=http
export MCP_HOST=0.0.0.0
export MCP_PORT=8000
export MCP_AUTH_TOKEN='long-random-secret'
export MCP_ALLOWED_HOSTS='your.domain.example'
export MCP_ALLOWED_ORIGINS='https://chatgpt.com,https://chat.openai.com'
python -m mcp_email_docs serve
```

2. Point the client at `https://your.domain.example/mcp` with header `Authorization: Bearer long-random-secret`.

Client support for remote MCP varies — confirm current ChatGPT / connector docs. For local-only use, prefer stdio clients above.

### Custom AI agent

Use any MCP SDK over stdio or Streamable HTTP. A ready-made stdio example lives in this repo:

```bash
# Dry-run (no Google side effects; no auth required)
python examples/agent_client.py

# Live (requires prior `auth`, real inbox + doc)
python examples/agent_client.py --live --to you@example.com --document 'https://docs.google.com/document/d/DOC_ID/edit'
```

See [examples/agent_client.py](examples/agent_client.py).

---

## Tools

### `send_email`

```json
{
  "to": ["you@example.com"],
  "subject": "Hello",
  "body": "Message body",
  "cc": [],
  "bcc": [],
  "is_html": false,
  "reply_to": null
}
```

- Success: `{"status":"sent","message_id":"…","thread_id":"…"}`
- Dry-run: `{"status":"dry_run", …}`

### `append_to_google_doc`

```json
{
  "document": "https://docs.google.com/document/d/DOCUMENT_ID/edit",
  "text": "Meeting notes…",
  "newline_before": true
}
```

`document` may be a raw ID or a full Docs URL.

- Success: `{"status":"appended","document_id":"…","characters_appended":N,"document_url":"…"}`
- Dry-run: `{"status":"dry_run", …}`

### `create_gmail_draft`

Saves a draft only; it never sends, schedules, or forwards.

```json
{
  "to": ["you@example.com"],
  "subject": "Weekly pulse – W52",
  "body": "Weekly pulse – W52\n\nRatings up, NPS flat.",
  "cc": [],
  "html_body": "<h2>Weekly pulse – W52</h2><p>Ratings <b>up</b>, NPS flat.</p>"
}
```

- `html_body` (optional, default `null`): when set, the draft is `multipart/alternative` with `body` as the `text/plain` part and `html_body` as the `text/html` part (both UTF-8). When omitted, the draft is a single `text/plain` message, exactly as before.
- Success: `{"status":"drafted","draft_id":"…","message_id":"…"}`
- Dry-run: `{"status":"dry_run", …}` (includes `html_body_bytes` when `html_body` is set)

### `create_google_doc` / `replace_google_doc_body`

```json
{
  "title": "Pulse – 2026-W52",
  "body": "# Weekly pulse\n\nRatings **up**, NPS **flat**.\n\n## Themes\n- Login · OTP delays\n- App ‑ crash on launch\n\n## Actions\n1. Fix OTP retry\n2. Ship crash fix\n---",
  "format": "markdown"
}
```

`replace_google_doc_body` takes `document` (ID or URL) instead of `title` and keeps the document's ID and title.

`format` (optional, default `"plain"`):

- `"plain"`: the body is written verbatim, exactly as before.
- `"markdown"`: only this subset is interpreted; everything else is written as plain text:

| Input | Result |
|---|---|
| `# line`, `## line`, `### line` | Heading 1 / 2 / 3, marker removed |
| `**text**` | Bold, markers removed; several per line; also inside headings and list items |
| `- item` or `• item` | Bulleted list paragraph (`BULLET_DISC_CIRCLE_SQUARE`) |
| `1. item` | Numbered list paragraph (`NUMBERED_DECIMAL_ALPHA_ROMAN`) |
| `---` or a line of `─` | Kept as plain text |

Consecutive list items of the same kind form one list; a blank or non-list line ends it. Unmatched asterisks (`2 * 3`, `**open`), `####`, `* item`, and quoted text pass through unchanged. In markdown mode, `replace_google_doc_body` also clears existing headings, bullets, and text styles so old formatting doesn't leak into the new body.

- Success: `{"status":"created"|"replaced","document_id":"…","document_url":"…","characters_written":N, …}`. In markdown mode `characters_written` counts the stripped text and the result includes `"format":"markdown"`.

### `get_google_doc`

Read-only. Returns `{"status":"ok","document_id":"…","document_url":"…","title":"…","body":"…"}`.

**Read-back rule:** `body` is the text of every paragraph joined in order, with the document's single final newline removed. Bullets and list numbers are rendered by Docs and are not part of the text. So for a doc written by this server:

- `format="plain"`: `body` equals the body that was written.
- `format="markdown"`: `body` equals the written body after line endings are normalized to `\n`, the leading `# `, `## `, `### `, `- `, `• ` or `N. ` marker (and any further spaces after it) is removed from each line that starts with one and has text after it, and each matched `**` pair is removed. All other characters are returned unchanged.

For the example above, `get_google_doc` returns:

```text
Weekly pulse

Ratings up, NPS flat.

Themes
Login · OTP delays
App ‑ crash on launch

Actions
Fix OTP retry
Ship crash fix
---
```

---

## MCP Inspector

**stdio:**

```bash
npx @modelcontextprotocol/inspector python -m mcp_email_docs serve
```

**Streamable HTTP:**

```bash
# PowerShell
$env:MCP_TRANSPORT="http"
$env:MCP_HOST="127.0.0.1"
$env:MCP_PORT="8000"
$env:MCP_AUTH_TOKEN="dev-token"
python -m mcp_email_docs serve
```

Connect Inspector to `http://127.0.0.1:8000/mcp` with `Authorization: Bearer dev-token`. Missing/wrong bearer → **401**; disallowed `Origin` → **403**.

---

## Spot-check (operator)

After configuring a client:

1. **Cursor** — enable the server, ask to send a short email to yourself (approve the tool prompt); confirm mail arrives (`E-CUR-01`).
2. **Claude Desktop or Claude Code** — append a unique line to a throwaway Google Doc; confirm it appears (`E-CLD-01`).
3. **Example agent** — `python examples/agent_client.py` lists both tools and returns dry-run JSON (`E-AGENT-01`).

---

## Docs

- [Problem statement](docs/ProblemSteatement.md)
- [Architecture](docs/architecture.md)
- [Implementation plan](docs/implementation-plan.md)
- [Evals](docs/evals.md)
- [Edge cases](docs/edge-cases.md)
- [Deployment plan (Railway)](docs/deployment-plan.md)
