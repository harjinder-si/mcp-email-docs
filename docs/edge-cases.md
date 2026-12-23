# Edge Cases: Email + Google Docs MCP Server

Catalog of edge cases for **mcp-email-docs** v1. Use as the hardening and unit-test matrix. Mapped to modules in `docs/architecture.md` and requirements in `docs/ProblemSteatement.md`.

**Legend:** Expected outcome is always an MCP tool error (`isError: true`) with a short actionable message unless noted as success / boot failure / silent sanitize.

---

## 1. `send_email` — input & validation

| ID | Case | Expected |
|---|---|---|
| SE-V01 | `to` missing or empty array | validation_error |
| SE-V02 | `to` contains invalid address (`not-an-email`, `a@`, `@b.com`) | validation_error |
| SE-V03 | `cc` / `bcc` invalid while `to` valid | validation_error |
| SE-V04 | Duplicate addresses across `to`/`cc`/`bcc` | Allow (Gmail accepts); do not fail |
| SE-V05 | `subject` empty string | validation_error (treat as required non-empty) |
| SE-V06 | `subject` longer than 998 characters | validation_error |
| SE-V07 | `subject` contains `\r`, `\n`, or spoofed header lines | Strip CR/LF; send sanitized subject |
| SE-V08 | Address fields contain `\r`/`\n` (header injection) | Strip or reject; never pass through to MIME headers |
| SE-V09 | `body` empty | validation_error |
| SE-V10 | `body` > 100 KB | validation_error |
| SE-V11 | `to`+`cc`+`bcc` > 20 recipients | validation_error |
| SE-V12 | `is_html=true` with plain-looking body | Success; send as `text/html` |
| SE-V13 | `is_html=false` (default) with HTML tags in body | Success; send as plain text (tags as literal text) |
| SE-V14 | `reply_to` invalid email | validation_error |
| SE-V15 | `reply_to` omitted | Success; no Reply-To header |
| SE-V16 | Unicode in subject/body (emoji, CJK) | Success; correct MIME encoding |
| SE-V17 | Very long single-line body without newlines | Success within size cap |
| SE-V18 | Leading/trailing whitespace on emails | Trim; validate trimmed form |
| SE-V19 | Plus-addressing / dots (`user+tag@gmail.com`) | Success if syntactically valid |
| SE-V20 | Internationalized domain (IDN) if provided | Accept if library/normalizer supports; else clear validation_error |

---

## 2. `send_email` — allowlist, limits, dry-run

| ID | Case | Expected |
|---|---|---|
| SE-L01 | `ALLOWED_RECIPIENT_DOMAINS` set; recipient outside list | validation_error / policy deny |
| SE-L02 | Allowlist set; all recipients inside list | Success path |
| SE-L03 | Allowlist empty | Allow all domains |
| SE-L04 | Allowlist match is case-insensitive on domain | `Example.COM` matches `example.com` |
| SE-L05 | CC/BCC outside allowlist even if `to` is allowed | Deny entire call |
| SE-L06 | Local rate limit exceeded (e.g. 30/hour) | rate_limited tool error; no API call |
| SE-L07 | Rate limit counter does not increment on validation failure | Counter unchanged |
| SE-L08 | `DRY_RUN=true` with valid input | No Gmail API call; dry-run success payload |
| SE-L09 | `DRY_RUN=true` with invalid input | validation_error (still validate) |
| SE-L10 | `DRY_RUN=true` does not consume send rate budget | Prefer: do not count dry-runs toward limit (document choice) |

---

## 3. `send_email` — auth & Gmail API

| ID | Case | Expected |
|---|---|---|
| SE-A01 | No `token.json` | auth_error: run `auth` |
| SE-A02 | Token missing `gmail.send` scope | auth_error: re-auth with required scopes |
| SE-A03 | Access token expired; refresh succeeds | Transparent retry; success |
| SE-A04 | Refresh token revoked / invalid | auth_error: re-auth |
| SE-A05 | Gmail API 429 | Retry up to 3; then rate_limited / upstream |
| SE-A06 | Gmail API 5xx | Retry up to 3; then upstream_error |
| SE-A07 | Gmail API 403 (account restriction / API disabled) | permission_denied or upstream; no useless retries |
| SE-A08 | Gmail API 400 malformed (should be rare post-validation) | upstream/validation; no retry |
| SE-A09 | Network timeout mid-send | Retry within budget; then upstream_error |
| SE-A10 | Success but missing `id` / `threadId` in response | upstream_error or best-effort partial fields; never crash |

---

## 4. `append_to_google_doc` — input & parsing

| ID | Case | Expected |
|---|---|---|
| AD-V01 | `document` empty | validation_error |
| AD-V02 | Raw document ID (alphanumeric/`_`/`-`) | Success path extract |
| AD-V03 | Full URL `https://docs.google.com/document/d/<ID>/edit` | Extract ID |
| AD-V04 | URL with query/hash (`?usp=sharing`, `#heading=…`) | Extract ID |
| AD-V05 | URL with `/preview` or `/mobilebasic` | Extract ID if pattern matches |
| AD-V06 | Docs URL missing ID segment | validation_error |
| AD-V07 | Drive file URL that is not a Doc | validation_error or not_found after API |
| AD-V08 | `document` is a random string / phishing URL | validation_error |
| AD-V09 | `text` empty / whitespace-only | validation_error |
| AD-V10 | `text` > size cap (align with 100 KB policy) | validation_error |
| AD-V11 | `newline_before=true` (default) | Prefix `\n` (or equivalent) before insert |
| AD-V12 | `newline_before=false` | Insert exactly `text` with no forced leading newline |
| AD-V13 | Unicode / emoji / RTL text | Success; correct character count |
| AD-V14 | Text containing control characters | Allow or strip NUL; never crash |
| AD-V15 | Extremely large valid-under-cap paste | Success; `characters_appended` accurate |

---

## 5. `append_to_google_doc` — API & dry-run

| ID | Case | Expected |
|---|---|---|
| AD-A01 | Doc does not exist | not_found |
| AD-A02 | Doc exists but account lacks edit access | permission_denied |
| AD-A03 | Doc is view-only link shared | permission_denied |
| AD-A04 | Token missing `documents` scope | auth_error |
| AD-A05 | Docs API 429 / 5xx | Retry ≤3; then mapped error |
| AD-A06 | Empty document body (new doc) | insertText at end still works |
| AD-A07 | Doc with existing content | Append at end of body, not overwrite |
| AD-A08 | `DRY_RUN=true` valid | No `batchUpdate`; dry-run payload with resolved `document_id` |
| AD-A09 | `DRY_RUN=true` malformed URL | validation_error before any API |
| AD-A10 | Returned `document_url` always canonical edit URL | `https://docs.google.com/document/d/<ID>/edit` |

---

## 6. Auth CLI & token file

| ID | Case | Expected |
|---|---|---|
| AU-01 | Missing `credentials.json` | CLI error with path hint; non-zero exit |
| AU-02 | Corrupt / wrong OAuth client JSON | Clear error |
| AU-03 | User denies consent in browser | Non-zero exit; no partial token write (or no usable token) |
| AU-04 | Successful auth | `token.json` written; mode `600` on Unix |
| AU-05 | Re-run `auth` with existing token | Overwrite / refresh consent as designed; still valid scopes |
| AU-06 | `GOOGLE_TOKEN_FILE` in non-existent directory | Create parents or clear error |
| AU-07 | Read-only filesystem for token path | Clear IO error |
| AU-08 | Scopes in token narrower than required | Detect at serve/tool time → auth_error |

---

## 7. Config, transport, logging

| ID | Case | Expected |
|---|---|---|
| CF-01 | `MCP_TRANSPORT` invalid value | Boot fail with message |
| CF-02 | HTTP bind `0.0.0.0` without `MCP_AUTH_TOKEN` | Refuse to start |
| CF-03 | HTTP bind `127.0.0.1` without token | Allow start (token still recommended) |
| CF-04 | HTTP request missing `Authorization` | 401; no tool execution |
| CF-05 | HTTP request wrong bearer token | 401 |
| CF-06 | HTTP request disallowed `Origin` | Reject per architecture |
| CF-07 | stdio mode: accidental `print()` to stdout | Must not happen; protocol corruption risk — guard in code review / test |
| CF-08 | Logs never include full body, full recipient list, or tokens at INFO | Redaction / omission |
| CF-09 | `.env` present vs absent | Defaults work; env overrides `.env` |
| CF-10 | Relative vs absolute credential paths | Resolve from process CWD; document client config should use absolute paths |

---

## 8. MCP protocol & client behavior

| ID | Case | Expected |
|---|---|---|
| MCP-01 | `tools/list` | Exactly two tools; full schemas + descriptions |
| MCP-02 | Unknown tool name | Protocol-level error; server does not crash |
| MCP-03 | Extra unexpected properties on tool args | Reject (Pydantic extra forbid) or ignore — pick forbid for safety |
| MCP-04 | Wrong types (`to` as string not array) | validation_error |
| MCP-05 | Concurrent tool calls (HTTP) | Safe; credentials refresh thread-safe |
| MCP-06 | Client cancels mid-call | Best-effort; no orphaned inconsistent local state (rate limit may still increment if send completed) |
| MCP-07 | Model calls send without user confirmation | Tool description + client approval UX; server still executes if client allows — not a server block |

---

## 9. Security / misuse

| ID | Case | Expected |
|---|---|---|
| SEC-01 | Prompt-injected “send to attacker@…” with allowlist on | Denied by allowlist |
| SEC-02 | Subject/body crafted for MIME smuggling via headers | Sanitization of header fields; body not copied into headers |
| SEC-03 | Path traversal in env-configured file paths | Only configured paths used; no user-arg file paths in v1 tools |
| SEC-04 | Secrets in repo | `credentials.json`, `token.json`, `.env` git-ignored |
| SEC-05 | Tool result leaking stack traces | Never; stderr only for traces |

---

## 10. Coverage mapping (tests)

| Area | Primary test file | Case ID prefix |
|---|---|---|
| Validation / sanitizers | `tests/test_validation.py` | SE-V*, AD-V*, SE-L01–05 |
| Send tool | `tests/test_send_email.py` | SE-L06–10, SE-A* |
| Append tool | `tests/test_append_doc.py` | AD-A* |
| Auth | `tests/test_auth.py` | AU-*, SE-A01–04 |
| Limits | `tests/test_limits.py` | SE-L06–07, SE-L10 |
| Config / HTTP | `tests/test_config.py` | CF-* |
| Manual / evals | `docs/evals.md` | MCP-*, live SE/AD acceptance |

Cases marked for manual-only (live Google): SE-A05–09 (spot-check), AD-A01–03, AD-A06–07, real Cursor/Claude sends.

---

## 11. Explicit non-cases (v1 out of scope)

Do not implement or fail tests for:

- Attachments, inline images, calendar invites
- Reading inbox / threads / drafts
- Creating or deleting docs; formatting (bold, headings)
- Multi-account token switching
- Shared rate limits across multiple server processes
- Full HTML sanitization / XSS filtering for email HTML

---

## Document status

| Item | Value |
|---|---|
| Sources | `docs/ProblemSteatement.md`, `docs/architecture.md` |
| Target | v1 |
| Companion | `docs/implementation-plan.md`, `docs/evals.md` |
