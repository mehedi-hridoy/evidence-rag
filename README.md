# EvidenceRAG

Evidence-grounded RAG with verifiable citations, plus a workbench for measuring whether a
retrieval pipeline change actually helped.

You upload documents, ask questions in a streaming chat, and every sentence of the answer can
carry citations that open the exact source passage. The same engine runs golden-set evaluations,
so any chat answer and any evaluation item produce the same kind of execution trace.

![A chat answer with its citation open: the source panel shows the cited passage and highlights the closest match](docs/images/chat-citation.png)

## Principles

These come from [PRD §1](docs/PRD.md) and are not negotiable.

1. **The user experience is real.** Upload, converse, watch answers stream, click citations,
   open the source passage, return to old conversations.
2. **The workbench is real.** Configure pipelines, run evaluations, compare runs and read traces.
   No decorative metrics: every number traces back to stored data.
3. **Both sides share one system.** A chat question runs through the same retrieval and
   generation code as a golden-set question and produces the same kind of trace.

## Features on `dev` today

Chat app (Next.js, `web/`)
- Collections: create, rename, delete with their documents and chats (hidden, not erased, ADR-0056); upload Markdown, TXT and PDF documents (PDFs up to 50 MB and 1,200 pages); delete documents (refused while an index build uses them, ADR-0029).
- Index builds: immutable, idempotent builds per collection (ADR-0027), triggered from the UI, API or CLI.
- Streaming chat over SSE with replay, stop (cancel) mid-generation, conversation history and follow-up turns with a windowed history.
- Answers carry `[cN]` citation markers mapped to sentences and to chunk spans; clicking opens the source passage with the closest sentences highlighted.
- The model is told to reply with a fixed phrase when the documents do not hold the answer (ADR-0032).
- Regenerate an answer, follow-up query rewrite, and a per-sentence check of the answer against its sources, in English and Bangla (ADR-0052, ADR-0055). It is a hint, not proof: it misses some wrong claims, flags some correct ones, and on a CPU often runs out of time on Bangla answers, which are then shown unchecked.
- Rename, delete and search chats; attach files from the composer.
- Links from chat answers to their traces.

How it works (`/workbench`): an animated diagram of the whole system.

Test results (`/workbench/results`, with run detail, comparison and trace pages)
- Resumable evaluation run executor (CLI), with per-item traces and stored metrics.
- Retrieval metrics at equal token budgets: Recall@B, Hit@B, MRR@10, budget fill.
- Run comparison: per-question wins/losses/ties, 95% paired bootstrap interval, exact McNemar on Hit@B (ADR-0036).
- Strict YAML pipeline configs with a stable hash (ADR-0033).
- Trace promotion into the golden set (API: `POST /traces/{id}/promote`).

Retrieval and core (written in plain Python + NumPy, no RAG frameworks)
- Fixed-size token chunker with overlap; evidence-span resolution to character offsets.
- pgvector exact search and a NumPy exact-cosine reference.
- BM25 with its own tokenizer and inverted index, RRF fusion and a hybrid retriever (ADR-0034, ADR-0035).
- Cross-encoder reranker.
- Deterministic dev/test golden split (ADR-0024); two frozen golden sets: 60 questions over the FastAPI docs and 83 over English and Bangla Wikipedia. Both were written and curated by AI agents; no human has reviewed them yet.

Platform
- FastAPI, PostgreSQL + pgvector, plain SQL (psycopg 3), numbered migrations, structured JSON logs, request IDs, a uniform error envelope.
- OpenAI-compatible LLM client with streaming, retries before the first token and a cache for evaluation; deterministic fake LLM and fake embedder for tests and demos.
- e5-small embedder pinned by ADR-0026 (optional image build).
- Optional access keys, rate limits and a Caddy TLS proxy for production.
- Docker Compose profile for the full stack ([docs/deploy.md](docs/deploy.md)).

## Measured results

Retrieval only, dev split, 2,000-token budget. Differences are paired against the vector baseline
with a 95% bootstrap interval, and an interval that includes zero counts as no detectable
difference.

| Retriever | FastAPI docs, Recall (n = 29) | English and Bangla Wikipedia, Recall (n = 43) |
|---|---|---|
| Vector (baseline) | 0.983 | 0.779 |
| BM25 | 0.897, no detectable difference | 0.500, worse |
| Hybrid (RRF) | 0.966, no detectable difference | 0.698, no detectable difference |
| Vector + English reranker | 0.983, no detectable difference | 0.465, worse |
| Vector on structure chunks | 0.966, no detectable difference | 0.872, better but fragile |

The structure-chunk result rests on 4 questions and disappears with 48 more tokens of budget, so
fixed chunks with plain vector search stay the default. The sets are small and agent-written, and
nothing was corrected for running four comparisons, so read these as a first measurement. Reports, method and limits: [docs/experiments](docs/experiments/README.md).

**The local chat profile uses a 1,000-token budget**, because a laptop CPU reads long prompts slowly.
At that budget vector recall is lower: 0.879 on the FastAPI docs and 0.616 on Wikipedia. In three
test questions, one run each, the first word took 14 to 19 seconds and the full answer 15 to 29
([ADR-0053](docs/adr/0053-chat-context-budget-is-a-deployment-setting.md)). In one later browser run, a long
answer took 50 seconds.

**Answers, graded by a second local model and not yet checked by a person** (dev split, 1,000-token
budget, one run): 26 of 29 answerable FastAPI questions were fully correct and 26 of 43 on Wikipedia.
All 13 unanswerable questions were refused, and so were 7 answerable ones. On Wikipedia, 17
answers fell short: in 9 the search had not found the answer, in 7 it had and the model or the grading
fell short, and 1 was mixed ([report](docs/experiments/2026-12-25-answer-quality.md)).

## Quick start

**The default LLM is a fake.** Without configuration (`EVIDENCERAG_LLM_PROVIDER=fake`) you can
exercise upload, index build, streaming and citations, but the answers are not real.

### Local use: `scripts/start.sh`

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 20.9 or newer (PATH or nvm). It runs the
database and the local model (Ollama) in Docker, and the API and web app on the host.

```bash
# once: download and register the model (about 2.7 GB)
docker compose up -d --wait llm
(cd backend && uv sync && uv run evidencerag llm setup --only erag-qwen3.5-4b-q4km)

scripts/start.sh
```

Open http://localhost:3000. Ctrl-C stops the API and web app; `docker compose stop db llm` stops
the rest. The script uses the real embedder and the local model. To use another
OpenAI-compatible endpoint, set `EVIDENCERAG_LLM_BASE_URL`, `EVIDENCERAG_LLM_API_KEY` and
`EVIDENCERAG_LLM_MODEL` in `backend/.env`.

### Everything in Docker

```bash
docker compose -p evidence-rag --profile app up -d --build
```

This uses the fake LLM and fake embedder unless configured below. Health:
http://127.0.0.1:8000/api/v1/health. **Rebuild the images after every pull** (`up -d --build`):
an old image refuses to start against a newer database.

A production instance with the local model needs a machine with at least 8 GB of RAM
([docs/deploy.md](docs/deploy.md)).

### Development with reload

```bash
docker compose up -d db            # Postgres + pgvector on localhost:5434
cd backend && uv sync
uv run evidencerag migrate
uv run uvicorn evidencerag.interfaces.api.app:create_app --factory --reload
```

## Configuration

Settings use the `EVIDENCERAG_` prefix (`backend/src/evidencerag/settings.py`). Put secrets in
`backend/.env` (git-ignored, read by compose).

| Variable | Default | Notes |
|---|---|---|
| `EVIDENCERAG_LLM_PROVIDER` | `fake` | set `openai` for any OpenAI-compatible endpoint |
| `EVIDENCERAG_LLM_API_KEY` | empty | |
| `EVIDENCERAG_LLM_MODEL` | `gpt-4o-mini` | |
| `EVIDENCERAG_LLM_BASE_URL` | `https://api.openai.com/v1` | point at another compatible server if needed |
| `EVIDENCERAG_LLM_NUM_CTX` | `8192` | context window of the model (over 1024); raise it for remote models |
| `EVIDENCERAG_LLM_REASONING_EFFORT` | `none` | a hosted LLM through `--profile app` needs it empty: `EVIDENCERAG_LLM_REASONING_EFFORT=` |
| `EVIDENCERAG_EMBEDDER` | `fake` in compose | `e5` for the real model, `gemini` for Google's hosted one (sends document text to Google; needs `EVIDENCERAG_EMBEDDER_API_KEY`) |

Real embedder: build the api image with the model extra, then select it.

```bash
WITH_MODEL=true docker compose -p evidence-rag --profile app build api
# then in backend/.env:  EVIDENCERAG_EMBEDDER=e5
```

The image bakes the pinned models (e5, reranker, NLI) and runs offline, so it is large. More in [docs/deploy.md](docs/deploy.md).

## Architecture

Layers point inward: `domain <- core <- adapters <- services <- interfaces`. `core` does no I/O;
this is enforced in CI by import-linter.

```mermaid
flowchart LR
  subgraph Interfaces
    WEB[Next.js app] --> API[FastAPI routers + SSE]
    CLI[CLI: ingest, build, run, metrics]
  end
  API --> SVC[Services: engine, runs, compare]
  CLI --> SVC
  SVC --> CORE[Core: chunking, BM25, RRF, metrics, stats, claims]
  SVC --> AD[Adapters: Postgres/pgvector, LLM, embedders, parsers]
  CORE --> DOM[Domain types]
  AD --> DOM
  AD --> PG[(PostgreSQL + pgvector)]
  AD --> LLM[LLM provider]
```

Code lives in `backend/src/evidencerag/{domain,core,adapters,services,interfaces}`. Decisions are
in [docs/adr](docs/adr/README.md); the ones worth reading first:

- [0026 embedding model pin](docs/adr/0026-embedding-model-pin.md), [0027 index-build identity](docs/adr/0027-index-build-identity.md)
- [0028 trace and run storage](docs/adr/0028-trace-and-run-storage.md)
- [0031 generation lifecycle and SSE replay](docs/adr/0031-generation-task-lifecycle-and-sse-replay.md)
- [0032 answer_question contract and citations](docs/adr/0032-answer-question-contract-and-citations.md)
- [0034 BM25](docs/adr/0034-lexical-retrieval-bm25.md), [0035 hybrid retrieval](docs/adr/0035-hybrid-retrieval-config-and-trace-stages.md)
- [0036 run comparison statistics](docs/adr/0036-run-comparison-statistics.md)

The full requirements are in [docs/PRD.md](docs/PRD.md).

## Evaluation workflow

CLI (from `backend/`, see `uv run evidencerag --help`):

```bash
uv run evidencerag ingest <folder> --collection <name> --test-set   # documents of a test set, hidden in the app
uv run evidencerag build --collection <name>     # immutable index build
uv run evidencerag config show <config.yml>      # validate a pipeline config and print its hash
uv run evidencerag run --golden golden/<corpus>/v1.jsonl --config <config.yml> --build <id>
uv run evidencerag metrics <run-id> --golden golden/<corpus>/v1.jsonl
```

Runs default to the dev split; the test split needs `--allow-test` and is for milestone gates.
Runs are resumable (`--resume`). Then open `/workbench/results` to browse runs, compare two runs
(paired bootstrap interval and McNemar, ADR-0036), and inspect any trace stage by stage.
Comparison and trace views are read-only in the UI; runs are started from the CLI.

## Development

From `backend/` (Postgres needed for integration tests: `docker compose up -d db`):

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports && uv run pytest -q
```

From `web/`: `npm ci && npm run lint && npm test && npm run build`.

Branches: `dev` (default) -> `qa` -> `main`, see [ADR-0022](docs/adr/0022-branching-and-promotion.md).
Test status and open gates: [docs/launch/test-report.md](docs/launch/test-report.md).

## License

MIT, see [LICENSE](LICENSE).

Scope: the MIT licence covers the code. The corpus B files in `corpus/bangladesh-wiki/` and the evidence quotes in `golden/bangladesh-wiki/` are Wikipedia text, licensed CC BY-SA 4.0 (see [corpus/bangladesh-wiki/LICENSE](corpus/bangladesh-wiki/LICENSE)), not MIT.
