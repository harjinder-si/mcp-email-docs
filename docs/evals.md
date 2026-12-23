# Evals: Email + Google Docs MCP Server

Lightweight evaluation checklist for **mcp-email-docs** v1. Not an LLM-judge harness—scripted/manual scenarios that prove acceptance criteria from `docs/ProblemSteatement.md` §11 and safety from `docs/architecture.md` / `docs/edge-cases.md`.

**How to use:** Run **Must** before calling v1 done. **Should** after core path works. **Manual** needs a real Google account and client. Automated items map to pytest; keep Google mocked in CI.

---

## 1. Eval dimensions

| Dimension | What “good” means |
|---|---|
| Discovery | Exactly two tools; schemas + descriptions complete |
| Correctness | Happy-path send/append match response contracts |
| Safety | Validation, dry-run, limits, no secret leakage |
| Auth | OAuth once; refresh; clear errors when broken |
| Transport | stdio and Streamable HTTP both work |
| Compatibility | Unchanged server works from listed clients |
| Resilience | Mapped errors; retries don’t hang forever |

---

## 2. Automated evals (pytest)

Run: `pytest` (CI-friendly; mock Google).

| ID | Priority | Scenario | Assert | Primary tests |
|---|---|---|---|---|
| E-DISC-01 | Must | `tools/list` equivalent / tool registry | Names `send_email`, `append_to_google_doc` only; descriptions non-empty; JSON schemas present | server or tool registration test |
| E-VAL-01 | Must | Bad email / empty body / bad doc URL | `isError`; actionable message; no raise to protocol layer | `test_validation.py` |
| E-VAL-02 | Must | Header injection in subject/addresses | CR/LF stripped or rejected; not present in MIME headers | `test_validation.py`, `test_send_email.py` |
| E-VAL-03 | Must | Oversize body / too many recipients | validation_error; no API mock call | `test_validation.py`, `test_limits.py` |
| E-SEND-DRY | Must | `DRY_RUN=true` valid send | No Gmail client invoke; dry-run status payload | `test_send_email.py` |
| E-DOC-DRY | Must | `DRY_RUN=true` valid append | No Docs `batchUpdate`; resolved `document_id` | `test_append_doc.py` |
| E-SEND-MOCK | Must | Mocked successful send | `{status, message_id, thread_id}` shape | `test_send_email.py` |
| E-DOC-MOCK | Must | Mocked successful append | `{status, document_id, characters_appended, document_url}` | `test_append_doc.py` |
| E-DOC-URL | Must | URL and raw ID both parse | Same `document_id` for paired fixtures | `test_validation.py` / `test_append_doc.py` |
| E-AUTH-01 | Must | Missing token / bad scopes | auth_error messaging | `test_auth.py` |
| E-ERR-01 | Must | Mapped Google 404/403/429 | Correct kind; no stack trace in tool payload | `test_send_email.py`, `test_append_doc.py` |
| E-RETRY-01 | Should | 503 then success | ≤3 attempts; eventual success | tool tests with mock sequence |
| E-LIM-01 | Should | Rate limit after N sends | rate_limited; further mock send not called | `test_limits.py` |
| E-ALLOW-01 | Should | Recipient domain allowlist | Outside domain denied | `test_validation.py` |
| E-HTTP-01 | Must | HTTP without / wrong bearer | 401; tool not run | `test_config.py` or HTTP integration |
| E-HTTP-02 | Must | Non-localhost bind without `MCP_AUTH_TOKEN` | Process refuses to start | `test_config.py` |
| E-LOG-01 | Should | INFO logs on send | No full body, full addresses, or tokens | logging unit / capsys on stderr |

---

## 3. Manual / live evals

Requires: GCP project, `credentials.json`, `python -m mcp_email_docs auth`, test inbox, throwaway Google Doc.

| ID | Priority | Scenario | Steps | Pass criteria |
|---|---|---|---|---|
| E-AUTH-LIVE | Must | OAuth CLI | Run `auth`; restart shell; start server | `token.json` exists; no browser on serve |
| E-SEND-01 | Must | Real send | From Cursor (or Inspector): send to yourself | Mail arrives; tool returns `status` sent + ids |
| E-DOC-01 | Must | Append by ID | Append unique string to throwaway doc | String at end of body |
| E-DOC-02 | Must | Append by URL | Same doc via full Docs URL | Appends again; no ID parse error |
| E-DRY-LIVE | Must | Dry-run live config | `DRY_RUN=true`; call both tools | No new mail; doc unchanged |
| E-INSP-STDIO | Must | MCP Inspector stdio | `npx @modelcontextprotocol/inspector` + stdio server | list + call both tools |
| E-INSP-HTTP | Must | MCP Inspector HTTP | Serve HTTP with bearer; connect Inspector | list + call; bad token rejected |
| E-AGENT-01 | Must | Custom MCP client script | Example SDK: list tools, dry-run or live call | Both tools callable without client-specific server code |
| E-CUR-01 | Must | Cursor stdio | `.cursor/mcp.json` per README | User approval prompt; send works |
| E-CLD-01 | Should | Claude Desktop or Claude Code | Config / `claude mcp add` | Same two tools; append works |
| E-AGY-01 | Should | Antigravity | Its MCP config | Tools available |
| E-GPT-01 | Nice | ChatGPT / remote HTTP | HTTPS endpoint if available | Connects per current client docs (may skip if unsupported) |

---

## 4. Acceptance criteria traceability

| Problem Statement §11 | Eval IDs |
|---|---|
| `tools/list` exactly two tools with schema + description | E-DISC-01, E-INSP-STDIO |
| `auth` stores token; later runs no browser | E-AUTH-LIVE, E-AUTH-01 |
| `send_email` from Cursor delivers mail | E-SEND-01, E-CUR-01 |
| `append_to_google_doc` from Claude; ID and URL | E-DOC-01, E-DOC-02, E-CLD-01, E-DOC-URL |
| stdio **and** Streamable HTTP via Inspector | E-INSP-STDIO, E-INSP-HTTP |
| Custom agent lists and calls both tools | E-AGENT-01 |
| `DRY_RUN=true` no side effects | E-SEND-DRY, E-DOC-DRY, E-DRY-LIVE |
| Invalid input → clear tool error | E-VAL-01–03 |
| HTTP rejects bad/missing bearer | E-HTTP-01, E-HTTP-02 |
| Unit tests mocked; no secrets committed | Automated suite + repo hygiene check in Phase 8 |

---

## 5. Scenario scripts (operator cheat sheet)

### 5.1 Discovery

1. Start server (stdio or HTTP).
2. List tools.
3. Confirm only `send_email` and `append_to_google_doc`.
4. Skim descriptions: must mention user confirmation / explicit user intent for send.

### 5.2 Dry-run pair

```text
DRY_RUN=true
send_email: to=[you@…], subject="mcp dry-run", body="ping"
append_to_google_doc: document=<url>, text="mcp dry-run"
```

Expect success-shaped dry-run responses; no mail; doc unchanged.

### 5.3 Live pair

```text
DRY_RUN=false
send_email: to=[you@…], subject="mcp live", body="ping <timestamp>"
append_to_google_doc: document=<id>, text="mcp live <timestamp>\n"
append_to_google_doc: document=<url>, text="mcp live url <timestamp>\n"
```

Expect inbox + two new trailing lines in the doc.

### 5.4 Negative pair

```text
send_email: to=["not-an-email"], …
append_to_google_doc: document="https://example.com/x", text="hi"
send_email: body of 200KB or 25 recipients
```

Expect tool errors; server stays up for the next call.

### 5.5 HTTP auth

```text
curl/Inspector without Authorization → 401
with wrong Bearer → 401
with correct MCP_AUTH_TOKEN → tools/list OK
```

---

## 6. Sign-off checklist

**Must (block release)**

- [x] E-DISC-01 *(pytest)*
- [x] E-VAL-01, E-VAL-02, E-VAL-03 *(pytest)*
- [x] E-SEND-DRY, E-DOC-DRY, E-SEND-MOCK, E-DOC-MOCK, E-DOC-URL *(pytest)*
- [x] E-AUTH-01 *(pytest)*
- [x] E-AUTH-LIVE *(manual — operator OAuth once)*
- [x] E-ERR-01 *(pytest)*
- [x] E-HTTP-01, E-HTTP-02 *(pytest)*
- [x] E-SEND-01, E-DOC-01, E-DOC-02, E-DRY-LIVE *(manual — live Google)*
- [x] E-INSP-STDIO, E-INSP-HTTP *(manual — MCP Inspector)*
- [x] E-AGENT-01 *(pytest dry-run via `examples/agent_client.py`)*
- [x] E-CUR-01 *(manual — Cursor approval UX)*
- [x] `pytest` green; secrets git-ignored (`.gitignore` + `tests/test_hygiene.py`)

**Should**

- [x] E-RETRY-01, E-LIM-01, E-ALLOW-01, E-LOG-01 *(pytest)*
- [ ] E-CLD-01, E-AGY-01 *(manual — client configs in README)*

**Nice**

- [ ] E-GPT-01 *(optional remote HTTP)*

| Signed off by | Date | Notes |
|---|---|---|
| automated suite | 2026-12-18 | Automated Must/Should pytest items green on v1.0.0; live/manual Must items remain for operator |
| operator + agent | 2026-12-19 | All Must items complete incl. E-CUR-01 (Cursor send_email → status sent, message_id 1a28aa654538d791) |

---

## 7. Future (post-v1)

When tool descriptions or agent behavior need tuning, add:

- Fixture transcripts: user intent → expected tool name + args (golden JSON).
- Small runner that scores an MCP-using agent against those fixtures.
- LLM-as-judge only for description clarity—not a substitute for the checks above.

---

## Document status

| Item | Value |
|---|---|
| Sources | `docs/ProblemSteatement.md`, `docs/architecture.md`, `docs/edge-cases.md` |
| Companion plan | `docs/implementation-plan.md` |
| Target | v1 |
