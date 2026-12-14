# ADR-0037: Launch Hardening: Access Key, Rate Limits and a TLS Reverse Proxy

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

The launch phase (PRD §13, week 22-24) puts one public instance on a small VM. PRD §2 and §8 say: no accounts; the public deployment sits behind a shared access key in a header and per-IP rate limits. PRD §14 lists abuse as a risk (access key, per-IP limits, upload size limits, provider spend cap). ADR-017 accepts that the key is visible to the browser, so it is a soft gate and the rate limits do the real work. ADR-0031 fixes one API process, so in-process state is the whole state. PRD §11 picks Caddy for TLS on one VM with Compose. The web SSE client is hand-written over `fetch` precisely so it can send headers (PRD §11, `web/lib/sse.ts`).

Note: the user waived the core-logic rule (PRD §3 rule 3) on 2026-12-12 for launch speed, so agents write this code. Before launch the user must still be able to explain these modules (PRD §3 rule 7).

## Options considered

- **Auth:** (a) shared bearer key(s) checked in the app; (b) an auth proxy (oauth2-proxy) with real identities: real security, but accounts are out of scope (PRD §2), and it adds a service and an IdP to run; (c) HTTP basic auth in Caddy: no app code, but the browser's fetch would need credentials and the API would be unprotected from inside the network.
- **Rate limits:** (a) in-memory token buckets in the API process: correct only with one worker, which ADR-0031 already requires; (b) Redis-backed buckets: survive restarts and scale out, but add a datastore that ADR-003 rules out and no second worker exists; (c) Caddy rate limiting: needs a third-party plugin and a custom build, and cannot tell a message send from a cheap GET without duplicating the route table.
- **Proxy and TLS:** (a) Caddy with automatic HTTPS; (b) nginx plus certbot: more familiar, but renewal is a cron job and SSE needs `proxy_buffering off` per location; (c) no proxy, uvicorn with TLS: no automatic certificates and two origins (CORS) for web and API.
- **SSE auth (the brief's `?access_key=` query parameter):** EventSource cannot send headers, so a query parameter would be the only way for it. Our client does not use EventSource, so the parameter buys nothing and puts the key in proxy logs, uvicorn's access log (which prints the query string) and browser history.

## Decision

1. **Access key.** Setting `EVIDENCERAG_ACCESS_KEYS`: a comma-separated list. Entries are stripped, empty entries dropped. An empty list turns the check off (local default). A configured key shorter than 16 characters fails startup.
   - Every `/api/v1` route except `GET /api/v1/health` requires `Authorization: Bearer <key>`. `OPTIONS` preflight requests are exempt (browsers never send credentials on a preflight). FastAPI's `/docs` and `/openapi.json` sit outside `/api/v1`, so the proxy sends them to `web`, not the API, and prod also sets `EVIDENCERAG_EXPOSE_DOCS=false` (#120); they are not public.
   - Comparison is constant time: hash the candidate with SHA-256 and `hmac.compare_digest` it against the SHA-256 of **every** configured key, OR-ing the results with no early exit. Equal-length digests mean the key length does not leak either.
   - Missing, malformed or wrong key: **401 `unauthorized`** (`retryable: false`) with `WWW-Authenticate: Bearer`, in the standard error envelope (PLT-4).
   - **Tech-lead change from the brief: no `?access_key=` query parameter on the SSE endpoint.** `GET /generations/{id}/events` takes the same header as every other route, because `web/lib/sse.ts` already uses `fetch` with custom headers (PRD §11 chose it over EventSource for this). If a header-less client is ever needed, add the parameter in a new ADR, together with Caddy log redaction of `access_key` and uvicorn's `--no-access-log` (the app's own access log records `path` only, not the query).
   - Keys are rotated by editing the list and restarting the API. Listing several keys allows an overlap window.
2. **Rate limits.** A pure token bucket in `core/rate_limit.py` (capacity = the per-minute limit, refill = limit / 60 per second, `now` passed in so tests need no clock), held in a dict on the app state. A check has no `await`, so the single event loop makes it atomic without a lock. This is valid only because there is one worker (ADR-0031 decision 9).
   - **Tech-lead change from the brief: the bucket key is (route class, client IP), not the access key.** The browser key is shared by every visitor (ADR-017), so a per-key bucket would be one global bucket and one abuser would lock everyone out. IPv6 clients are grouped by /64. The key gates access; the IP is the identity for limits.
   - **Route classes and defaults (per minute):** `messages` 10 (`POST /conversations/{id}/messages` **and** `POST /messages/{id}/regenerate`, since both start an LLM generation); `uploads` 20 (`POST /collections/{id}/documents`); `builds` 5 (`POST /collections/{id}/index-builds` and `POST /runs`, since an evaluation run makes one LLM call per question); `other` 120 (everything else, including SSE subscribes and reconnects). Each is a setting.
   - **Tech-lead addition:** one global bucket for the `messages` class (default 60/min, a setting) on top of the per-IP one, so many IPs together cannot exceed a known LLM spend rate. The provider-side spend cap stays the final backstop (PRD §14).
   - Over the limit: **429 `rate_limited`** (`retryable: true`) with `Retry-After` in whole seconds (rounded up). The limiter runs **before** the key check, so wrong-key guesses are rate limited too. Health is exempt.
   - Memory: when the dict exceeds 10,000 entries, drop buckets idle for more than 10 minutes (an idle bucket is full anyway). No background task.
   - `EVIDENCERAG_RATE_LIMIT_ENABLED` (default true); the test settings fixture turns it off, and limiter tests turn it on explicitly.
3. **Client IP.** Setting `EVIDENCERAG_TRUSTED_PROXIES`: a list of CIDRs, default empty. If the TCP peer is in it, the client IP is the rightmost `X-Forwarded-For` entry that is not itself a trusted proxy; otherwise it is the peer address and `X-Forwarded-For` is ignored. Caddy replaces a client-sent `X-Forwarded-For` by default (it trusts no upstream proxies), so the rightmost entry is the real client. The prod Compose network has a fixed subnet, which is the trusted CIDR. Do not run uvicorn with `--forwarded-allow-ips='*'`.
4. **Reverse proxy.** Caddy 2 with automatic HTTPS (Let's Encrypt, HTTP-01) for one site address from `DOMAIN` (ACME account email from `ACME_EMAIL`), both read from `.env.prod`. Single origin: `/api/*` goes to `api:8000`, everything else to `web:3000`. So CORS is not needed in prod, and the web build uses a same-origin API base.
   - SSE: `flush_interval -1` on the API upstream, and no `encode` (compression) on `/api/*`, so events are never buffered. The 15 s heartbeat (PRD §7) keeps idle streams open.
   - `request_body max_size 17MB` for the whole site: `EVIDENCERAG_MAX_REQUEST_BYTES` (16 MiB) plus multipart headroom. The app still enforces its own 413.
   - Headers on every response: `Strict-Transport-Security: max-age=31536000; includeSubDomains` (no `preload` yet), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, a same-origin `Content-Security-Policy` (`default-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, which replaces `X-Frame-Options`), and `-Server`. The CSP allows `'unsafe-inline'` for scripts and styles because Next.js emits inline scripts; nonces are deferred.
   - No Caddy access log is configured (Caddy logs nothing per request by default); the API's own access log records the path only. If a Caddy `log` directive is added, keep the default redaction of `Authorization` (never enable `log_credentials`).
5. **Compose `prod` profile.** A `caddy` service (`caddy:2.10-alpine`) in profile `prod` is the only service that publishes ports: 80, 443 and 443/udp. A `docker-compose.prod.yml` override removes the published ports of `api`, `web` and `db` (`ports: !reset []`), pins the network subnet, and sets the access keys, trusted proxies and a non-default database password from `.env`. The Caddy `data` volume is persistent, so certificates survive restarts (re-issuing on every deploy would hit Let's Encrypt rate limits).

## Consequences (trade-offs accepted)

- The key is a soft gate: anyone who can read the web bundle or the browser's storage has it (ADR-017). Real protection is the per-IP limits, the global message bucket and the provider spend cap.
- Limits reset when the API restarts, and a client with many IPs gets many buckets. Both are acceptable for a demo instance; the global bucket bounds spend.
- Shared NATs (an office, a mobile carrier) share one IP and therefore one bucket.
- Rotating a key needs an API restart and breaks every client holding the old key until it is re-entered.
- One more service (Caddy) to keep updated, and its config is not covered by the Python test suite. A smoke check after deploy (TLS, `/api/v1/health`, one SSE stream through the proxy) covers it.
- Tests must cover: health without a key, 401 with a missing/wrong key, 200 with any listed key, preflight without a key, 429 with `Retry-After`, regenerate counted as `messages`, `X-Forwarded-For` ignored from an untrusted peer and honoured from a trusted one.

## Revisit if

- More than one API worker or instance is needed: limits move to a shared store (a Postgres table, or Redis with a new ADR against ADR-003), together with the ADR-0031 revisit.
- Abuse is observed (spend spikes, upload floods, many IPs): add per-identity keys or a real auth proxy (oauth2-proxy) and a CAPTCHA on first use.
- A client that cannot send headers (EventSource, a third-party embed) must be supported: then the SSE query-parameter fallback with log redaction.
- Accounts come into scope: replace the shared key with real authentication.
