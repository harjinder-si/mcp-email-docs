# Implementation Plan: Email + Google Docs MCP Server

Lean build plan for **mcp-email-docs** v1. Expands the build order in `docs/ProblemSteatement.md` §12 and phases in `docs/architecture.md` §18. Edge coverage lives in `docs/edge-cases.md`; verification scenarios in `docs/evals.md`.

---

## 0. Goals & constraints

| | |
|---|---|
| **Ship** | Two MCP tools (`send_email`, `append_to_google_doc`); stdio + Streamable HTTP; OAuth; dry-run; tests; README |
| **Stack** | Python 3.11+, FastMCP, Google API client libs, Pydantic, pytest |
| **Constraints** | Client-agnostic; least-privilege scopes; no secrets in repo; stdout clean in stdio |
| **Out of scope** | Read mail, attachments, create docs, multi-tenant, UI |

**Definition of Done (project):** All acceptance criteria in Problem Statement §11 checked; unit tests green with mocks; evals checklist in `docs/evals.md` completed for must-pass items.

---

## Phase 1 — Scaffold & empty server

**Outcome:** Package installs; empty FastMCP serves over stdio; Inspector connects.

| Task | Files | DoD |
|---|---|---|
| 1.1 Create `pyproject.toml`, package layout, `.gitignore`, `.env.example` | root, `src/mcp_email_docs/` | `pip install -e .` / `uv sync` works |
| 1.2 CLI stub: `serve` / `auth` | `__main__.py` | `python -m mcp_email_docs --help` |
| 1.3 Minimal FastMCP app (no tools or placeholder) | `server.py` | stdio process stays up |
| 1.4 Logging setup (stderr only) | `logging_setup.py` | No stdout noise |
| 1.5 Smoke in MCP Inspector (stdio) | — | Session initializes |

**Exit:** Inspector shows a live server.

---

## Phase 2 — Config & auth

**Outcome:** Settings load from env; `auth` writes `token.json`; tools can obtain credentials.

| Task | Files | DoD |
|---|---|---|
| 2.1 Typed settings + validation (HTTP bind/token rules) | `config.py` | CF-01–03 covered by unit tests |
| 2.2 OAuth desktop flow, scopes, token load/refresh | `auth.py` | `auth` CLI completes once with real GCP project |
| 2.3 Secure token write (`600` where possible) | `auth.py` | AU-04 |
| 2.4 `get_credentials` / service builder for Gmail + Docs | `auth.py` | Missing token → clear error |

**Exit:** Second `auth` not required for subsequent local serves; mocked auth tests pass.

---

## Phase 3 — `send_email`

**Outcome:** Tool registered; dry-run + mocked send; one live self-send.

| Task | Files | DoD |
|---|---|---|
| 3.1 `SendEmailInput` + sanitizers | `validation.py` | SE-V* core cases |
| 3.2 MIME build + Gmail send + dry-run | `gmail_tool.py` | SE-L08–09; mock SE-A* |
| 3.3 Register tool with strong description | `server.py` | Appears in `tools/list` |
| 3.4 Live send to self (DRY_RUN off) | — | Mail received |

**Exit:** Eval E-SEND-01 / E-SEND-DRY pass.

---

## Phase 4 — `append_to_google_doc`

**Outcome:** ID/URL parse; append via `insertText`; dry-run + one live append.

| Task | Files | DoD |
|---|---|---|
| 4.1 Doc ID/URL extraction | `validation.py` / `docs_tool.py` | AD-V02–08 |
| 4.2 `batchUpdate` + dry-run + response shape | `docs_tool.py` | AD-A06–10 (mock + live) |
| 4.3 Register tool | `server.py` | Exactly two tools total |
| 4.4 Live append on throwaway doc (ID and URL) | — | Text at end of body |

**Exit:** Eval E-DOC-01 / E-DOC-02 / E-DOC-DRY pass.

---

## Phase 5 — Safety layer

**Outcome:** Limits, error taxonomy, retries, redacted logging.

| Task | Files | DoD |
|---|---|---|
| 5.1 Caps + allowlist + rate limit | `limits.py`, `validation.py` | SE-L01–07 |
| 5.2 Error mapping (no stack traces to client) | `errors.py` | Taxonomy in architecture §10 |
| 5.3 Retry helper (429/5xx, max 3) | shared util used by tools | Unit with fake clock/errors |
| 5.4 INFO redaction | `logging_setup.py` + handlers | CF-08 |

**Exit:** Invalid input never crashes; edge-case unit coverage for validation/limits/errors.

---

## Phase 6 — Streamable HTTP

**Outcome:** Same tools over HTTP with bearer auth.

| Task | Files | DoD |
|---|---|---|
| 6.1 HTTP transport boot from settings | `server.py` | Bind host/port |
| 6.2 Bearer check + Origin policy | `server.py` / middleware | CF-04–06 |
| 6.3 Refuse non-localhost without token | `config.py` | Boot failure |
| 6.4 Inspector over HTTP | — | `tools/list` + call |

**Exit:** Eval E-HTTP-* must-pass items green.

---

## Phase 7 — Docs, clients, example agent

**Outcome:** README with per-client configs; custom agent script works.

| Task | Files | DoD |
|---|---|---|
| 7.1 README: GCP setup, auth, env, security notes | `README.md` | Operator can onboard cold |
| 7.2 Config snippets: Cursor, Antigravity, Claude Desktop, Claude Code, ChatGPT/HTTP, custom | `README.md` | Problem Statement §7 table |
| 7.3 Minimal MCP client example (list + call both tools) | `examples/` or README | Eval E-AGENT-01 |
| 7.4 Spot-check Cursor + one Claude client | — | Real tool approval UX |

**Exit:** Compatibility section of evals signed off.

---

## Phase 8 — Tests & finalize

**Outcome:** Automated suite; secrets hygiene; acceptance sign-off.

| Task | Files | DoD |
|---|---|---|
| 8.1 Expand pytest per edge-case mapping §10 | `tests/*` | Mocks only for Google |
| 8.2 Confirm `.gitignore` / no secrets | — | Problem Statement §11 last item |
| 8.3 Run `docs/evals.md` checklist | — | All **Must** items checked |
| 8.4 Align version string / package metadata | `pyproject.toml`, `__init__.py` | Installable via `uvx` / `python -m` |

**Exit:** v1 ready.

---

## Suggested task graph

```
Phase 1 ──► Phase 2 ──► Phase 3 ──┐
                      └► Phase 4 ──┼──► Phase 5 ──► Phase 6 ──► Phase 7 ──► Phase 8
```

Phases 3 and 4 can proceed in parallel after auth. Phase 5 should land before treating HTTP or client demos as “done.”

---

## Tracking checklist

- [x] Phase 1 scaffold + Inspector stdio
- [x] Phase 2 auth CLI + token reuse
- [x] Phase 3 `send_email` (dry-run + live)
- [x] Phase 4 `append_to_google_doc` (dry-run + live)
- [x] Phase 5 validation / limits / errors / logging
- [x] Phase 6 Streamable HTTP + bearer
- [x] Phase 7 README + client snippets + example agent
- [x] Phase 8 tests + evals sign-off

---

## Document status

| Item | Value |
|---|---|
| Sources | `docs/ProblemSteatement.md`, `docs/architecture.md` |
| Companions | `docs/edge-cases.md`, `docs/evals.md` |
| Target | v1 |
