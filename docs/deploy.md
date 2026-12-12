# Running the full stack

One machine, Docker only:

    docker compose --profile app up -d --build
    # web: http://127.0.0.1:3000   api: http://127.0.0.1:8000/api/v1/health
    docker compose --profile app stop api web

`docker compose up -d db` still starts only Postgres (tests, local dev).
The api container applies migrations (`evidencerag migrate`) on every start, then runs
uvicorn with ONE worker (ADR-0031: the SSE event log is in memory).

## Configuration

Settings use the `EVIDENCERAG_` prefix. Put secrets in `backend/.env` (optional, git-ignored,
read by compose as `env_file`; never baked into images).

| Variable | Default in compose |
|---|---|
| `EVIDENCERAG_DATABASE_URL` | `db:5432` inside the network |
| `EVIDENCERAG_EMBEDDER` | `fake` (image built without model) |
| `EVIDENCERAG_LLM_PROVIDER` | `fake` |
| `EVIDENCERAG_CORS_ORIGINS` | localhost/127.0.0.1:3000 (JSON list) |

Build args: `WITH_MODEL` (api), `NEXT_PUBLIC_API_BASE` (web; baked in at build time, so
rebuild web after changing it).

## Real embedder and LLM

- Embedder: `WITH_MODEL=true docker compose --profile app build api` (adds torch and
  sentence-transformers, large image), then set `EVIDENCERAG_EMBEDDER=e5` in `backend/.env`.
  The model downloads on first use.
- LLM: in `backend/.env` set `EVIDENCERAG_LLM_PROVIDER=openai`, `EVIDENCERAG_LLM_API_KEY=...`,
  and optionally `EVIDENCERAG_LLM_BASE_URL` / `EVIDENCERAG_LLM_MODEL`.

## Smoke test

`scripts/smoke.sh [BASE_URL]` (default `http://127.0.0.1:8000`) runs health, upload, index build, chat, stream and citation checks against the stack, and prints PASS or FAIL.
