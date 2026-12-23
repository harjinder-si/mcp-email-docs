# Deployment Plan: Railway (Streamable HTTP)

Deploy **mcp-email-docs** v1 as a remote, single-user MCP server on [Railway](https://railway.com) over HTTPS. The local stdio setup (Cursor, Claude Desktop) is unchanged; this adds a remote endpoint for HTTP clients (Claude Code over HTTP, ChatGPT-style connectors, custom agents, MCP Inspector).

**Status:** Phases 1–4 done; Phase 5 mostly done (see `docs/evals.md` §6a). Service `mcp-email-docs` in project `happy-growth` (Free plan; new projects blocked), domain `mcp-email-docs-production-eedf15f6.up.railway.app`, volume at `/data`, running with `DRY_RUN=true`. Google consent screen is still **Testing** (weekly re-auth). Next: Phase 6 go-live.

---

## 1. Scope

| | |
|---|---|
| **Ship** | One Railway service running `python -m mcp_email_docs serve` with `MCP_TRANSPORT=http`, reachable at `https://<service>.up.railway.app/mcp` |
| **Users** | One operator, one Google account (same as v1 architecture §3.2) |
| **Replicas** | Exactly **1** (rate limiter and token file are per-process) |
| **Out of scope** | Multi-tenant OAuth, custom domain on Free plan, Vercel/serverless, CI/CD pipelines |

### Target topology

```
MCP client ──HTTPS──► Railway edge (TLS, *.up.railway.app)
                          │  Authorization: Bearer <MCP_AUTH_TOKEN>
                          ▼
                 mcp-email-docs (0.0.0.0:$PORT)
                   BearerTokenMiddleware → Host/Origin check → tools
                          │
                          ├── /data/token.json  (Railway volume; refreshed in place)
                          └──HTTPS──► Gmail API / Docs API
```

---

## 2. Railway plan constraints

Confirm in the Railway dashboard (**Workspace → Settings → Plans**) before Phase 2.

| Plan | Projects | Services/project | Volume | Custom domain | Behavior |
|---|---|---|---|---|---|
| Trial (first 30 days) | 2 | 5 | 0.5 GB | 1 | Always-on; stops when trial/credits end |
| **Free** | **1** | **3** | 0.5 GB | No (container services) | **Sleeps when idle**, wakes on request |
| Hobby ($5/mo) | 50 | 50 | 5 GB | 2 | Always-on |

This service needs **1 service + 1 volume**, no database.

- **Free plan:** if your one project is already used, add this as a service inside it (if it has < 3 services) instead of a new project.
- **Sleep:** the first request after idle has a cold start (a few seconds). MCP clients may time out on that first call; retry once. Use Hobby if that is unacceptable.
- **Domain:** Free plan uses the generated `*.up.railway.app` domain only. That is fine for this plan.

---

## 3. Pre-deploy decisions

| ID | Decision | Recommended |
|---|---|---|
| D-01 | Deploy source | `railway up` from local CLI (no GitHub needed) **or** GitHub repo — both must exclude secrets |
| D-02 | Google token on Railway | Bootstrap from env var into a volume file (Phase 1) |
| D-03 | Google consent screen status | Switch to **In production** (see §8.1) so the refresh token does not expire every 7 days |
| D-04 | Recipient restriction | Set `ALLOWED_RECIPIENT_DOMAINS` (e.g. `gmail.com`) — limits damage if the bearer token leaks |
| D-05 | First deploy mode | `DRY_RUN=true` until verification passes |

---

## 4. Phase 1 — Code changes (before first deploy)

The current HTTP mode is close to deploy-ready (non-loopback bind refuses to start without `MCP_AUTH_TOKEN`; Host/Origin allowlists supported). Two gaps:

| Task | File | Why | Done when |
|---|---|---|---|
| 1.1 Fall back to Railway's `PORT` when `MCP_PORT` is unset | `config.py` | Railway injects `PORT`; app currently reads only `MCP_PORT` (default 8000) → 502 if they differ | Unit test: `PORT=1234`, no `MCP_PORT` → port 1234; `MCP_PORT` still wins |
| 1.2 Bootstrap token from `GOOGLE_TOKEN_JSON` | `auth.py` (or `config.py` startup hook) | No local file on Railway; `auth` needs a browser so it can't run there | If `GOOGLE_TOKEN_FILE` is missing and `GOOGLE_TOKEN_JSON` (base64 of `token.json`) is set, write it to `GOOGLE_TOKEN_FILE` with private perms at startup; an existing file is **not** overwritten (keeps refreshed tokens) |
| 1.3 Never log `GOOGLE_TOKEN_JSON` | `logging_setup.py` | Secret hygiene | Redaction test covers the new variable |
| 1.4 Ignore file for CLI uploads | `.railwayignore` | `railway up` must not upload `credentials.json`, `token.json`, `.env`, `.cursor/` | File mirrors secret entries in `.gitignore`; hygiene test checks it |
| 1.5 Pin Python version | `.python-version` (`3.12`) | Deterministic Railpack build | Build log shows Python 3.12 |

**Not needed at runtime:** `credentials.json`. The authorized-user `token.json` already contains `client_id`, `client_secret`, and `refresh_token`, which is all refresh needs.

**Health checks:** leave Railway's healthcheck path **unset**. Every path is behind the bearer middleware and would return 401. (Optional later: an unauthenticated `/healthz` that returns only `ok`.)

Exit: `pytest` green with the new tests; local run of `MCP_TRANSPORT=http MCP_HOST=0.0.0.0 PORT=8080 MCP_AUTH_TOKEN=x` serves on 8080.

**Phase 1 status: done.** All five tasks landed with tests. Bootstrap runs at server startup and again lazily before the token is loaded. Local gotcha: the repo's `.env` sets `MCP_PORT=8000`, which wins over `PORT`; this only affects local runs because `.env` is excluded from Railway uploads.

---

## 5. Phase 2 — Railway project setup

1. Install the CLI: `npm i -g @railway/cli`, then `railway login`.
2. In `d:\MCP`: `railway init` (new project) **or** `railway link` (existing Free-plan project → add a new empty service named `mcp-email-docs`).
3. **Volume:** service → **Settings → Volumes → New volume**, mount path `/data`.
4. **Domain:** service → **Settings → Networking → Generate Domain**. Note the host, e.g. `mcp-email-docs-production.up.railway.app`.
5. **Replicas:** keep at 1. **Region:** any.
6. **Start command** (service → Settings → Deploy):

```bash
python -m mcp_email_docs serve
```

---

## 6. Phase 3 — Secrets and variables

Generate secrets locally (PowerShell):

```powershell
# Bearer token (keep a copy for client configs)
[Convert]::ToBase64String((1..48 | ForEach-Object { Get-Random -Max 256 }) -as [byte[]])

# token.json → base64 for GOOGLE_TOKEN_JSON
[Convert]::ToBase64String([IO.File]::ReadAllBytes("D:\MCP\token.json"))
```

Set in Railway (service → **Variables**). Mark secrets as sealed where available.

| Variable | Value | Secret |
|---|---|---|
| `MCP_TRANSPORT` | `http` | |
| `MCP_HOST` | `0.0.0.0` | |
| `MCP_AUTH_TOKEN` | generated bearer token | **yes** |
| `MCP_ALLOWED_HOSTS` | `<domain>,<domain>:*` (both forms; case-sensitive) | |
| `MCP_ALLOWED_ORIGINS` | empty for CLI/agent clients; add exact origins (e.g. `https://chatgpt.com`) only for browser-based clients | |
| `GOOGLE_TOKEN_FILE` | `/data/token.json` | |
| `GOOGLE_TOKEN_JSON` | base64 of local `token.json` | **yes** |
| `ALLOWED_RECIPIENT_DOMAINS` | e.g. `gmail.com` | |
| `DRY_RUN` | `true` (first deploy) | |

Do **not** set `MCP_PORT` (Phase 1.1 picks up Railway's `PORT`). Do **not** upload `credentials.json`.

---

## 7. Phase 4–6 — Deploy, verify, go live

### Phase 4 — First deploy (dry-run)

```powershell
railway up
```

Railpack installs a bare `pyproject.toml` project only when a lock file exists, so keep `uv.lock` committed (regenerate with `uv lock` after changing dependencies). Without it the container fails with `No module named mcp_email_docs`.

Check deploy logs for:

```
Starting mcp-email-docs 1.0.0 (transport=http host=0.0.0.0 port=<PORT> bearer=required)
```

### Phase 5 — Verify (`DRY_RUN=true`)

Replace `<domain>` and `<token>`.

| ID | Check | Command / action | Pass |
|---|---|---|---|
| E-RWY-01 | No bearer | `curl.exe -i -X POST https://<domain>/mcp` | **401** |
| E-RWY-02 | Wrong bearer | same with `-H "Authorization: Bearer wrong"` | **401** |
| E-RWY-03 | Tool discovery | `npx @modelcontextprotocol/inspector --cli --transport http --server-url https://<domain>/mcp --header "Authorization: Bearer <token>" --method tools/list` | Exactly `send_email`, `append_to_google_doc` |
| E-RWY-04 | Dry-run calls | Inspector `tools/call` for both tools | `status: dry_run`; no mail; doc unchanged |
| E-RWY-05 | Host allowlist | Request with `Host: evil.example` | **421** |
| E-RWY-06 | Secrets absent | Railway logs + deployed files | No token values, no `credentials.json` in image |
| E-RWY-07 | Cold start (Free) | Wait for sleep, call `tools/list` | Succeeds (retry once allowed) |

### Phase 6 — Go live

1. Set `DRY_RUN=false` → Railway redeploys.
2. Send one email to yourself and append one line to the throwaway doc (same as E-SEND-01 / E-DOC-01).
3. Redeploy once more and call `append_to_google_doc` again — proves `/data/token.json` survived (E-RWY-08).
4. Tick the E-RWY items in `docs/evals.md`.

### Client config (remote)

Claude Code:

```bash
claude mcp add --transport http email-docs-remote https://<domain>/mcp --header "Authorization: Bearer <token>"
```

Cursor (`.cursor/mcp.json`, alongside the local stdio entry):

```json
{
  "mcpServers": {
    "email-docs-remote": {
      "url": "https://<domain>/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

Do not commit a config file containing the real bearer token.

---

## 8. Operations

### 8.1 Google token lifetime

| Consent screen status | Refresh token lifetime | Action |
|---|---|---|
| External, **Testing** | ~7 days | Re-auth weekly (see 8.2) |
| External, **In production** (unverified) | Long-lived | One-time "unverified app" warning for your own account; recommended |

### 8.2 Re-auth / rotate the Google token

1. Locally: `python -m mcp_email_docs auth`.
2. Update `GOOGLE_TOKEN_JSON` in Railway with the new base64 value.
3. Delete `/data/token.json` so bootstrap rewrites it: `railway ssh` → `rm /data/token.json`, then redeploy. (Bootstrap never overwrites an existing file.)

### 8.3 Rotate the bearer token

Change `MCP_AUTH_TOKEN` in Railway (auto-redeploys) → update every client config. Rotate immediately if it may have leaked.

### 8.4 Monitoring

- Railway **Logs** tab: INFO lines show `send_email ok message_id=…` without bodies or full addresses.
- Free plan keeps 3 days of logs; Hobby keeps 7.
- Watch for `auth_error` (token expired/revoked) and `rate_limited` (30 live sends/hour/process).

### 8.5 Cost

One small Python service is well within $5/month of usage on Free or Hobby; the Free plan's sleep keeps idle cost near zero.

---

## 9. Rollback and kill switch

| Situation | Action | Effect |
|---|---|---|
| Suspect misuse | Set `DRY_RUN=true` | No mail sent, no doc writes; endpoint stays up |
| Token leaked | Rotate `MCP_AUTH_TOKEN`; revoke app access at [myaccount.google.com/permissions](https://myaccount.google.com/permissions) | Old clients rejected; Google token invalidated |
| Bad deploy | Railway **Deployments** → previous deployment → **Redeploy** | Previous build restored |
| Stop entirely | Remove the generated domain or delete the service | Endpoint unreachable |

Local stdio clients keep working throughout; they don't depend on Railway.

---

## 10. Security checklist

- [ ] `MCP_AUTH_TOKEN` is long and random; stored only in Railway variables and client configs
- [ ] `MCP_ALLOWED_HOSTS` set to the Railway domain (both forms)
- [ ] `ALLOWED_RECIPIENT_DOMAINS` set
- [ ] `credentials.json`, `token.json`, `.env` not in the deploy upload or git
- [ ] Exactly 1 replica
- [ ] Client tool-approval prompts left enabled
- [ ] First deploy ran with `DRY_RUN=true`

---

## 11. Sign-off

| ID | Priority | Item |
|---|---|---|
| E-RWY-01–04 | Must | Auth rejection, discovery, dry-run calls |
| E-RWY-05, 06 | Must | Host allowlist, no secret leakage |
| E-RWY-08 | Must | Live send + append; token survives redeploy |
| E-RWY-07 | Should | Cold start on Free plan |

---

## Document status

| Item | Value |
|---|---|
| Sources | `docs/architecture.md` §3.2 / §6, `README.md`, [Railway pricing](https://railway.com/pricing), [Railway remote MCP guide](https://railway.com/guides/deploy-remote-mcp-server.md) |
| Target | v1.1 (remote HTTP on Railway) |
| Next step | Phase 6 go-live (`DRY_RUN=false`, E-RWY-08) |
