# Setup, API and evaluation

The short version is in the [README](../README.md).

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 20.9 or newer.

**With real answers, on your computer.** Plan for about 13 GB of disk plus the Python packages, downloaded once,
and at least 8 GB of memory (16 GB is comfortable).

```bash
git clone https://github.com/mehedi-hridoy/evidence-rag.git && cd evidence-rag
docker compose up -d --wait llm
(cd backend && uv sync && uv run evidencerag llm setup --only erag-qwen3.5-4b-q4km)
scripts/start.sh
```

Open http://localhost:3000. Ctrl-C stops the app; `docker compose stop db llm` stops the rest.

**Quick look, everything in Docker.** No model download, but the answers are placeholders from a fake model.

```bash
docker compose --profile app up -d --build web
```

**With a hosted model.** Put `EVIDENCERAG_LLM_BASE_URL`, `EVIDENCERAG_LLM_API_KEY` and
`EVIDENCERAG_LLM_MODEL` in `backend/.env` (ignored by git), then run `scripts/start.sh`. Add
`EVIDENCERAG_GENERAL_BELOW=0.86` to get general answers to questions that are not about your files. Your questions
and the passages found then go to that provider.

All settings start with `EVIDENCERAG_` and are in
[settings.py](../backend/src/evidencerag/settings.py). Servers, TLS, access keys and upgrades:
[docs/deploy.md](deploy.md). Rebuild the Docker images after every pull.

## API

Read it online in the [API reference](https://petstore.swagger.io/?url=https://raw.githubusercontent.com/mehedi-hridoy/evidence-rag/main/docs/openapi.json)
(Swagger, made from [docs/openapi.json](openapi.json)). To send requests, run the app and open
http://127.0.0.1:8000/docs. All paths start with `/api/v1`. The public demo closes the evaluation paths.

| Area | Paths |
|---|---|
| Documents | `/collections`, `/collections/{id}/documents`, `/documents/{id}/passages` |
| Index | `/collections/{id}/index-builds`, `/index-builds/{id}` |
| Chat | `/conversations`, `/conversations/{id}/messages`, `/messages/{id}/regenerate` |
| Live answer | `/generations/{id}/events` (SSE), `/generations/{id}/cancel` |
| Evaluation | `/runs`, `/comparisons`, `/evaluation/summary`, `/traces/{id}`, `/pipeline-configs` |

## Evaluate a change yourself

Test runs start from the command line, can be interrupted and resumed, and appear under **Test results**. Start the
database and install the models once:

```bash
docker compose up -d --wait db
cd backend
cp -n .env.example .env
uv sync --extra model
uv run evidencerag migrate
uv run evidencerag ingest ../corpus/bangladesh-wiki --collection wiki --test-set
uv run evidencerag build --collection wiki     # prints the build id
```

Then run the default search and the one you want to compare with it, on the same build:

```bash
G=../golden/bangladesh-wiki/v1.jsonl
uv run evidencerag run --golden $G --config ../configs/baseline.yaml --build <build-id>
uv run evidencerag run --golden $G --config ../configs/hybrid.yaml --build <build-id>
uv run evidencerag metrics <run-id> --golden $G     # once for each run
```

**Test results** in the app then shows the difference with its interval.
Comparisons use a paired bootstrap interval and an exact McNemar test
([ADR-0036](adr/0036-run-comparison-statistics.md)). CI also fails if search quality on a small fixed set changes.

## Technology, and why

| Part | Choice | Why this one |
|---|---|---|
| API | Python 3.12, FastAPI | Async streaming, typed requests, OpenAPI for free |
| Database | PostgreSQL 18, pgvector | Text, vectors, chats and results in one place, with transactions ([PRD, ADR-003](PRD.md)) |
| Database access | psycopg 3, plain SQL | Every query is visible; no ORM ([PRD, ADR-011](PRD.md)) |
| Vector search | Exact, no approximate index | An approximate index would add its own misses to the test results ([PRD, ADR-004](PRD.md)) |
| Embeddings | `multilingual-e5-small`, pinned | Free, local, English and Bangla ([ADR-0026](adr/0026-embedding-model-pin.md)) |
| Keyword search | Own BM25 | Postgres full-text search is not BM25 ([ADR-0034](adr/0034-lexical-retrieval-bm25.md)) |
| Language model | Any OpenAI-compatible server; Qwen3.5 4B locally | No lock-in; picked by a measured comparison ([ADR-0042](adr/0042-bakeoff-outcome-generator-prompt-and-llm-memory.md)) |
| Sentence check | mDeBERTa entailment model | Multilingual, runs on a CPU ([ADR-0045](adr/0045-multilingual-nli-model-mdeberta-xnli.md)) |
| Streaming | Server-Sent Events | One direction is enough; resuming is part of the standard ([ADR-0031](adr/0031-generation-task-lifecycle-and-sse-replay.md)) |
| PDF text | PDFium, Poppler for Bangla pages | PDFium is fast enough for a small server ([ADR-0071](adr/0071-pdfium-for-pdf-text.md)); Poppler reads Bangla letters correctly ([ADR-0054](adr/0054-poppler-for-bangla-pdfs.md)) |
| Pages | Next.js, React, TypeScript, Tailwind | API types are generated, so a backend change breaks the build, not the user |
| Checks | ruff, mypy strict, import-linter, pytest, Vitest, Playwright | All run in GitHub Actions on every pull request |

## Measured results of the plain search pipelines

![The "Test results" page: graded answers on two test sets, and how much of the needed text each kind of search found](images/test-results.png)

The screenshot shows search with room for 1,000 tokens, which the local app uses; the table below uses 2,000.

**Retrieval.** The share of the needed text that was found (recall) with room for 2,000 tokens. Each row is
compared with the first on the same questions; "no clear difference" means that the 95% interval includes zero.

| Search | FastAPI docs, 29 questions | English and Bangla Wikipedia, 43 questions |
|---|---|---|
| **By meaning (default)** | **0.983** | **0.779** |
| Keywords, BM25 | 0.897, no clear difference | 0.500, worse |
| Both, RRF | 0.966, no clear difference | 0.698, no clear difference |
| By meaning, then an English reranker | 0.983, no clear difference | 0.465, worse |
| By meaning, split at headings | 0.966, no clear difference | 0.872, better but fragile |

**What did not work:** the English reranker made the bilingual set much worse, and keyword search and fusion
brought no clear gain. Splitting at headings did better on Wikipedia with 1,000 and with 2,000 tokens of room, but
each win rests on 4 questions and is gone at 2,048 and 4,000, so the default stayed for now.

**Answers** of the local 4B model with 1,000 tokens of room: 26 of 29 fully right on the FastAPI docs and 26
of 43 on Wikipedia. All 13 questions without an answer in the documents were refused, and so were 7 that had
one. On a laptop CPU the median answer took 21 and 29 seconds.

**Read these with care.** The test sets are small and were written by AI agents, a second model graded the
answers, and no person has checked either yet. The held-back test questions have not been used.
Method, intervals and failures: [search on Wikipedia](experiments/2026-12-23-corpus-b-retrieval.md),
[search on FastAPI](experiments/2026-12-23-retrieval-comparisons-fastapi-v1.md),
[answers](experiments/2026-12-25-answer-quality.md), [all reports](experiments/README.md).
