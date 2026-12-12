# Test report (launch)

Status: template plus what is known on 2026-12-12. Test suites were not run for this document;
counts are static counts of the source on `dev` at 0133730.

## Test layers

| Layer | Where | Count | Notes |
|---|---|---|---|
| Backend unit | `backend/tests/unit` | 308 `def test_` | pure logic: chunking, BM25, RRF, metrics, stats, claims, API units |
| Backend integration | `backend/tests/integration` | 400 `def test_` (31 files) | real Postgres/pgvector (`docker compose up -d db`) |
| Break-it | `backend/tests/integration/test_workbench_breakit.py` | included above | adversarial checks on the workbench read API |
| Frontend (vitest) | `web/**/*.test.ts(x)` | 10 files | api client, SSE, chat model/hook/route, markdown, message bubble, workbench views |
| Docker smoke | manual, see below | 1 run | full stack via compose |

Backend total: 708 `def test_` (`grep -rc "def test_" backend/tests | awk`). Parametrized tests
expand to more cases at run time, so the pytest-reported number will be higher.

## CI jobs (`.github/workflows`)

- `backend.yml`: `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy src`, `lint-imports`, `pytest` (Postgres 18 service, ADR-0020).
- `web.yml`: `npm ci`, `npm run lint`, `npm test`, `npm run build`.
- `promotion-guard.yml`: checks the source branch is allowed for the target branch (ADR-0022).

## Docker smoke (2026-12-12)

Stack: `docker compose --profile app up -d --build`, fake LLM, fake embedder.

| Check | Result |
|---|---|
| api and db containers | healthy |
| web pages | HTTP 200 |
| document upload | works |
| index build | works |
| chat stream | works, 2 citations in the answer |

This proves the wiring end to end. It says nothing about answer quality, because the LLM and
embedder were fakes.

## Latest suite results

| Suite | Result | Date | Commit |
|---|---|---|---|
| backend (ruff, mypy, lint-imports, pytest) | TODO | | |
| web (lint, test, build) | TODO | | |

## Open gates

| Gate | Issue | State |
|---|---|---|
| Golden set freeze | #18 | open; candidates are drafted for corpus A, not frozen |
| Determinism baseline | #51 | open |
| Chat gate | #77 | open |

## Known gaps

- No retrieval or answer metrics have been published; they need the frozen golden set.
- Real-LLM and real-embedder (e5) paths are not covered by the smoke above.
- In progress elsewhere, not covered here: TXT/PDF parsers, reranker, regenerate, query rewrite, verifier, access keys, TLS proxy.
