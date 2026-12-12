# Pre-launch security and abuse audit

Scope: API and web app on `dev` (0133730), public behind an access key whose holders are semi-trusted.
Each defect has a `strict` xfail test in `backend/tests/integration/test_security_audit.py` (or
`web/lib/security.test.tsx`, `it.fails`). When a fix lands, the test XPASSes and CI goes red until the
marker is removed. No product code was changed.

Dependencies: `pip-audit` (installed backend environment) and `npm audit --omit=dev` (web) report no
vulnerabilities, so there is nothing high or critical to list.
Secrets: none committed (regex scan of tracked files and history for key patterns). `backend/.env` is in
`.gitignore` and `backend/.dockerignore`; `web/.gitignore` and `web/.dockerignore` both exclude `.env*`.

## Findings (ordered by severity)

### HIGH-1: markdown parser ReDoS, one upload can freeze the API — **Fixed in #117**
- Where: `backend/src/evidencerag/adapters/parsers/markdown.py:70,72` (`_ATX_CLOSE`, `_ATTR`), applied at `:129` and, for `_ATTR` via `_clean`, `:135`.
- Repro: `parse(("# a" + " " * 20000 + "b\n").encode())` takes ~7.5 s (tabs ~5 s, `"# a" + " "*20000 + "b {"` ~5.6 s). Growth is super-quadratic, so a 2 MiB heading line (within `max_file_bytes`) does not finish in any useful time. Parsing runs in `anyio.to_thread` but `re` holds the GIL, so the event loop (all SSE streams, health checks) stalls too. 8 such files fit in one 16 MiB request.
- Test: `test_heading_parse_time_is_linear_in_input_size` (3 params).
- Fix: replace the regexes with linear code (`rstrip(" \t")`, then strip trailing `#` run only if preceded by whitespace; find the attr block with `rfind("{")`), and cap heading line length (e.g. ignore headings over 1,000 chars). Add a parse timeout or run parsing in a process pool with a deadline.

### MED-1: unbounded concurrent generations (LLM cost and DoS) — **Fixed in #119**
- Where: `backend/src/evidencerag/services/conversations.py:send_message` (only the per-conversation `ONE_STREAMING` index limits work); `GenerationRegistry.start` has no cap.
- Repro: create 40 conversations, POST a message to each: all 40 return 202 and run concurrently. With `llm_provider=openai` this is 40 paid streaming calls per second per key holder.
- Test: `test_concurrent_generations_across_conversations_are_bounded`.
- Fix: global semaphore (`max_concurrent_generations`, 429 with `Retry-After`), plus a per-IP/per-key rate limit at the proxy and a max_tokens cap on the LLM call.

### MED-2: passage offsets beyond int64 give 500 — **Fixed in #119**
- Where: `backend/src/evidencerag/interfaces/api/routers/documents.py:17-18` (`start`/`end` only `ge=0`).
- Repro: `GET /api/v1/documents/<uuid>/passages?start=9223372036854775808&end=9223372036854775808` returns 500 `internal_error` (Postgres error from the oversized integer; logged as an unhandled exception).
- Test: `test_passage_offsets_beyond_int64_are_4xx`.
- Fix: `le=2**31 - 1` on both parameters (as `before_seq` already does).

### MED-3: degenerate chunk size amplifies work — **Fixed in #119**
- Where: `schemas.py:67` (`chunk_tokens` `ge=1`) and `routers/index_builds.py:44`.
- Repro: `POST /collections/{id}/index-builds {"chunk_tokens":1,"overlap_tokens":0}` returns 202. A 2 MiB document becomes ~400k chunks and embeddings; 200 files per request multiply that. Only one build runs at a time (`max_concurrent_builds=1`), so a holder can also monopolise the build slot (others get 409).
- Test: `test_index_build_rejects_degenerate_chunk_size`.
- Fix: `ge=32` (or the smallest size the experiments support), cap total chunks per build, cap documents/bytes per collection.

### MED-4: web, forged citation chips and prototype lookup — **Fixed in #118**
- Where: `web/components/markdown-text.tsx:12-13` (`urlTransform` keeps every `cite:` URL), `:32-36` (`sources[marker]` on a plain object).
- Repro: model output (steerable by an uploaded document) of `[Verified by Nature](cite:c1)` renders a chip with arbitrary label that opens source c1; `[x](cite:__proto__)` resolves `sources["__proto__"]` (Object.prototype, truthy, `document_id` undefined) and is treated as resolvable.
- Tests: `web/lib/security.test.tsx` "model-authored cite: links..." and "cite:__proto__..." (`it.fails`).
- Fix: only accept `cite:` URLs whose marker matches `^c\d+$` and whose label equals the marker; look sources up with `Object.hasOwn` or a `Map`.

### MED-5 (design note for the access key): no tenant isolation — **Addressed by the access key and rate limits (#108, ADR-0037); multi-tenant isolation is out of scope for v1**
- Where: all routers; `GET /conversations`, `/generations/{id}/events`, `/generations/{id}/cancel`, `/traces/{id}`, `/documents/{id}/passages`, `/traces/{id}/promote` take only an id; the list endpoints return every id, so any key holder can read or cancel anyone's chats and write golden drafts.
- Repro: any second client calls `GET /api/v1/conversations`, then `GET /api/v1/generations/<gid>/events`.
- Test: none (needs the access-key design). Decide whether key holders share one namespace (document it, treat all data as shared) or scope rows to a key id. Keep the key out of `NEXT_PUBLIC_*` (it would ship to every browser), and add the header to CORS `allow_headers` in `app.py:145`, which currently lists only Content-Type, Idempotency-Key and Last-Event-ID.
- Related: no quota on collections, documents, conversations or pipeline configs (storage exhaustion), and no rate limit on CPU-heavy reads such as `/comparisons`.

### LOW-1: web, deep markdown crashes the chat page — **Fixed in #118**
- Where: `web/components/markdown-text.tsx` (recursive React render), no `error.tsx` or error boundary under `web/app`.
- Repro: render `"> ".repeat(3000) + "deep"` (6 KB of model output): `RangeError: Maximum call stack size exceeded`.
- Test: `web/lib/security.test.tsx` "renders 3000 nested blockquote levels..." (`it.fails`).
- Fix: add `app/error.tsx` and an error boundary around message bubbles; fall back to plain text above a nesting/length threshold.

### LOW-2: filenames with path components — **Fix in review: #120**
- Where: `backend/src/evidencerag/interfaces/api/routers/collections.py:120` (only length and category `Cc` checked); stored verbatim by `services/ingest.py`.
- Repro: upload `../../etc/passwd.md`, `a/b/c.md`, `..\..\win.md`, `x.md/`: all 200 and returned unchanged. Not exploitable today (the name is never used as a filesystem path), but a future export or download would be.
- Test: `test_filename_with_path_components_is_rejected_or_reduced`.
- Fix: store `PurePosixPath(name.replace("\\", "/")).name`, reject empty or `..`.

### LOW-3: bidi override characters accepted — **Fix in review: #120**
- Where: `schemas.py:9-10` (`has_control_chars` is `Cc` only) and `collections.py:120`.
- Repro: filename `invoice‮fdp.md` is stored and shown as `invoicedf p.md`-style spoof. Same for collection names and conversation titles.
- Test: `test_bidi_override_in_filename_is_rejected`.
- Fix: also reject categories `Cf` (or at least U+202A-202E, U+2066-2069) and `Zl`/`Zp`.

### LOW-4: interactive docs and OpenAPI public — **Fix in review: #120**
- Where: `interfaces/api/app.py:134` (`FastAPI(...)` with default `docs_url`, `redoc_url`, `openapi_url`).
- Repro: `GET /docs`, `/redoc`, `/openapi.json` return 200 (`/docs` loads assets from a CDN).
- Test: `test_interactive_docs_are_not_served`.
- Fix: setting `EVIDENCERAG_EXPOSE_DOCS` defaulting to false in production, or `docs_url=None` etc.

### LOW-5: no hardening headers — **Fix in review: #120**
- Where: `app.py` middleware; `web/next.config.ts` (no `headers()`).
- Repro: API responses lack `X-Content-Type-Options: nosniff`; the web app sets no CSP, `X-Frame-Options`/`frame-ancestors`, `Referrer-Policy`.
- Test: `test_api_responses_carry_nosniff`.
- Fix: add the headers in a small middleware and in `next.config.ts`; a CSP of `default-src 'self'; img-src 'self' data:; connect-src 'self' <api>` adds defence in depth to the renderer.

### LOW-6: CORS rejection is not an envelope — **Fix in review: #120**
- Where: Starlette `CORSMiddleware` (`app.py:141-147`) returns text/plain "Disallowed CORS origin" with 400 on a foreign preflight.
- Test: `test_cors_preflight_rejection_uses_the_error_envelope`. Cosmetic; the rejection itself is correct. The public instance must set `EVIDENCERAG_CORS_ORIGINS` to the real web origin (default is localhost only).

## Checked, no defect found (guard tests pass)
- Upload caps: per-file 2 MiB (413), 201 files (413), 1001 files (Starlette 400), `Content-Length` over 16 MiB (413), chunked (411). Caveat: caps are only enforced after Starlette has spooled the multipart body (limited by the declared `Content-Length`, which the HTTP server enforces); a proxy limit of ~16 MiB in front is recommended.
- Content-type spoofing: the type is ignored, the suffix decides; a binary `.md` returns 422 `parse_failed`, a markdown `.pdf` returns 415.
- Deeply nested markdown (200k `>`, 100k list markers, 500k `[`) parses in milliseconds; the parser is not recursive.
- Cursors (garbage, NUL, 60 KB, wrong shape, out-of-range dates), `limit`, ids, `before_seq`, `Last-Event-ID` and `Idempotency-Key` (length, control chars, reuse with a different body) are rejected with 4xx envelopes (also covered by existing attack tests).
- Error envelope: 60+ malformed requests across all routers return the `{error:{code,message,retryable}}` shape, with no stack trace, SQL or driver text (`test_every_error_is_a_leak_free_json_envelope`).
- CORS: no wildcard, no credentials, foreign origin gets no `Access-Control-Allow-Origin`.
- SSE: stalled readers are bounded by TCP backpressure (the generator awaits `send`), live logs stop at generation end, `Last-Event-ID` is capped at 9 digits. No per-generation subscriber cap exists (low; each costs one task and no DB connection while live).
- Web renderer: raw HTML is not interpreted, `img` is disallowed, `javascript:`/`data:`/`vbscript:` (including entity and case obfuscation) never reach an `href`, external links use `rel="noopener noreferrer"`, `/\host` is percent-encoded by micromark.
- Compose: DB is bound to 127.0.0.1 with a development password; change both when deploying.
