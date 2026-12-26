# EvidenceRAG

[![backend checks](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/backend.yml/badge.svg?branch=dev)](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/backend.yml)
[![web checks](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/web.yml/badge.svg?branch=dev)](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/web.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](backend/pyproject.toml)
[![Node 20.9+](https://img.shields.io/badge/Node-20.9%2B-5FA04E)](web/package.json)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Ask questions about your own documents, and check every answer against the passage it came from.**

**[Try the live demo](https://evidencerag.vercel.app)** (no sign-up) ·
[API reference](https://petstore.swagger.io/?url=https://raw.githubusercontent.com/mehedi-hridoy/evidence-rag/main/docs/openapi.json) ·
[API status](https://evidencerag-api.onrender.com/api/v1/alive)

![A chat answer with its citation open: the source panel shows the cited passage and highlights the closest match](docs/images/chat-citation.png)

EvidenceRAG is a retrieval-augmented generation (RAG) app with citations, built with FastAPI,
PostgreSQL/pgvector and Next.js. Apps like this give fluent answers, but two things are usually missing:

1. **For the reader: a reason to trust the answer.** Here a sentence carries a citation, a click opens
   the exact passage, a second model checks the sentence against it, and the app says so when the
   documents do not hold the answer.
2. **For the builder: a way to know if a change helped.** Here a search change is compared with the old
   pipeline on the same questions, with a confidence interval. Several popular ideas did not help, and
   [the results say so](#measured-results).

It works in English and Bangla (Bengali), runs on one computer without a paid service, and uses no RAG
framework: chunking, BM25, rank fusion, metrics and statistics are plain Python and NumPy that you can read.

**Find your way:** [Features](#features) · [How it works](#how-it-works) · [Architecture](#architecture) ·
[Technology](#technology-and-why) · [Results](#measured-results) · [Run it](#run-it) ·
[Workflow](#how-the-project-is-built) · [Contribute](#contribute)

## Features

| | |
|---|---|
| **Chat** | Answers stream word by word. Stop, regenerate, follow-up questions, rename, delete and search chats. |
| **Citations** | A citation opens the passage in the document, with the closest sentence highlighted. |
| **Sentence check** | A small entailment model marks sentences that their passage does not support. |
| **Honest "not found"** | When the documents do not hold the answer, the app says so. It looks a second time first. |
| **Documents** | PDF, Markdown and text files up to 50 MB, grouped in collections. Summaries of a whole document or one chapter. |
| **General questions** | A message that is not about the files gets a general answer, clearly marked as having no source. |
| **English and Bangla** | Also across languages: a question in one can be searched again in the language of the documents. |
| **Evaluation** | Test runs, comparisons with intervals, and a step-by-step trace of any answer. |

## How it works

![The "How it works" page of the app: the path of a question and of a document through the system](docs/images/how-it-works.png)

**Adding a document**

1. The text is read. PDFs and large files are read in a separate process with time and memory limits.
2. It is cut into passages of 256 tokens that overlap by 32. Each keeps its exact character positions.
3. An embedding model turns each passage into 384 numbers. Unchanged text is not embedded twice.
4. Passages and vectors are stored in PostgreSQL as an *index build* that never changes afterwards.

**Asking a question**

```mermaid
flowchart TD
  Q[Question] --> R[Follow-up? Rewrite it to stand alone]
  R --> S[Search: the 20 passages closest in meaning]
  S --> G{About the files?}
  G -- no --> GA[General answer, marked as having no source]
  G -- yes --> B[Keep the best passages that fit the token budget]
  B --> W[Model writes from those passages only and cites them]
  W --> F{Not found?}
  F -- yes --> L[Look once more: meaning and keywords together]
  L --> W2[Answer, or say it was not found]
  F -- no --> C[Check each sentence against its passage]
  W2 --> C
  C --> T[Show the answer with its sources; store the trace]
```

Search by meaning alone is the default, because nothing else measured clearly better on both test sets.
Keyword search (BM25), both together (RRF) and a reranker can be switched on in a config file.
[docs/architecture.md](docs/architecture.md) explains every step, with the code that does it.

## Architecture

```mermaid
flowchart LR
  WEB[Next.js pages] -- REST and SSE --> API[FastAPI]
  CLI[Command line] --> SVC
  API --> SVC[Services: chat, ingest, test runs]
  SVC --> CORE[Core: chunking, BM25, RRF, metrics, statistics]
  SVC --> AD[Adapters]
  AD --> PG[(PostgreSQL and pgvector)]
  AD --> EMB[Embedding and checking models]
  AD --> LLM[Any OpenAI-compatible LLM]
```

- **One engine for chat and evaluation.** Both run the same `answer_question` code and store the same kind
  of trace. A few chat-only steps (general answers, the second look) are left out of test runs.
- **Dependencies point inward:** `domain <- core <- adapters <- services <- interfaces`. `core` does no
  input or output. CI fails if an import breaks the rule.
- **An answer belongs to the server, not to the connection.** Events are numbered, so a page that loses its
  connection resumes where it stopped.

Data model, stream events, layers and failure cases: [docs/architecture.md](docs/architecture.md).

## Technology, and why

| Part | Choice | Why this one |
|---|---|---|
| API | Python 3.12, FastAPI | Async streaming, typed requests, OpenAPI for free |
| Database | PostgreSQL 18, pgvector | Text, vectors, chats and results in one place, with transactions ([PRD, ADR-003](docs/PRD.md)) |
| Database access | psycopg 3, plain SQL | Every query is visible; no ORM ([PRD, ADR-011](docs/PRD.md)) |
| Vector search | Exact, no approximate index | An approximate index would add its own misses to the test results ([PRD, ADR-004](docs/PRD.md)) |
| Embeddings | `multilingual-e5-small`, pinned | Free, local, English and Bangla ([ADR-0026](docs/adr/0026-embedding-model-pin.md)) |
| Keyword search | Own BM25 | Postgres full-text search is not BM25 ([ADR-0034](docs/adr/0034-lexical-retrieval-bm25.md)) |
| Language model | Any OpenAI-compatible server; Qwen3.5 4B locally | No lock-in; picked by a measured comparison ([ADR-0042](docs/adr/0042-bakeoff-outcome-generator-prompt-and-llm-memory.md)) |
| Sentence check | mDeBERTa entailment model | Multilingual, runs on a CPU ([ADR-0045](docs/adr/0045-multilingual-nli-model-mdeberta-xnli.md)) |
| Streaming | Server-Sent Events | One direction is enough; resuming is part of the standard ([ADR-0031](docs/adr/0031-generation-task-lifecycle-and-sse-replay.md)) |
| PDF text | pdfplumber, Poppler for Bangla pages | pdfplumber garbles Bangla letters; Poppler reads them ([ADR-0054](docs/adr/0054-poppler-for-bangla-pdfs.md)) |
| Pages | Next.js, React, TypeScript, Tailwind | API types are generated, so a backend change breaks the build, not the user |
| Checks | ruff, mypy strict, import-linter, pytest, Vitest, Playwright | All run in GitHub Actions on every pull request |

## Measured results

![The "Test results" page: graded answers on two test sets, and how much of the needed text each kind of search found](docs/images/test-results.png)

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
Method, intervals and failures: [search on Wikipedia](docs/experiments/2026-12-23-corpus-b-retrieval.md),
[search on FastAPI](docs/experiments/2026-12-23-retrieval-comparisons-fastapi-v1.md),
[answers](docs/experiments/2026-12-25-answer-quality.md), [all reports](docs/experiments/README.md).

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
[settings.py](backend/src/evidencerag/settings.py). Servers, TLS, access keys and upgrades:
[docs/deploy.md](docs/deploy.md). Rebuild the Docker images after every pull.

## API

Read it online in the [API reference](https://petstore.swagger.io/?url=https://raw.githubusercontent.com/mehedi-hridoy/evidence-rag/main/docs/openapi.json)
(Swagger, made from [docs/openapi.json](docs/openapi.json)). To send requests, run the app and open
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
([ADR-0036](docs/adr/0036-run-comparison-statistics.md)). CI also fails if search quality on a small fixed set changes.

## Project layout

```
backend/src/evidencerag/   domain, core, adapters, services, interfaces (API and CLI)
backend/tests/             unit and integration tests
web/                       Next.js app, unit tests and browser tests (web/e2e)
configs/                   search pipelines to compare
golden/, corpus/           test questions and the documents they are about
docs/                      requirements, architecture, decisions, experiments, deployment
deploy/, scripts/          model setup, TLS proxy, start script
.claude/, CLAUDE.md        rules and roles for the AI agents that work on the project
```

## How the project is built

```mermaid
flowchart LR
  I[Issue: what done means] --> D[Design; a decision record if it matters]
  D --> B[Branch and tests]
  B --> R[Review]
  R --> C[CI green]
  C --> DEV[dev]
  DEV --> QA[qa: check again]
  QA --> MAIN[main: production]
```

| Step | A real example |
|---|---|
| An issue says what "done" means | [#255: visitors of the demo must not see each other's files](https://github.com/mehedi-hridoy/evidence-rag/issues/255) |
| A decision is written down before the code: options, choice, price | [ADR-0069](docs/adr/0069-private-spaces-limits-and-login-for-the-public-demo.md), one of [these](docs/adr/README.md) |
| One pull request with its tests, reviewed before it is merged | [#256: private spaces](https://github.com/mehedi-hridoy/evidence-rag/pull/256) |
| CI runs every check, and guards which branch may go where | [backend](.github/workflows/backend.yml), [web](.github/workflows/web.yml), [promotion](.github/workflows/promotion-guard.yml) |
| A change in search is measured, and a poor result is published too | [Search on Wikipedia](docs/experiments/2026-12-23-corpus-b-retrieval.md) |

**AI agents do much of this work, in the open.** Much of the code was written with AI coding agents under review.
Their rules are in [CLAUDE.md](CLAUDE.md) and their roles (product manager, tech lead, engineer, QA, DevOps, mentor)
in [.claude/agents](.claude/agents). An agent may design, build, test and review. The maintainer sets the goals and
decides what goes to production. Decision records say who accepted them.

## The public demo

[evidencerag.vercel.app](https://evidencerag.vercel.app) runs on free plans only: the pages on Vercel, the API on
Render, PostgreSQL on Neon, and Google's Gemini for the answers.

- Each visitor gets a private space without signing up. Daily limits apply, and files and chats are deleted after about a week.
  Signing in with Google is optional: it keeps them for about 30 days and opens them on other devices.
- Questions and files are sent to Google, which may use them to train its AI. Do not upload anything private.
- On a small free server the first answer can take about ten seconds, later ones a few seconds.

How it is kept private and within the free limits: [ADR-0069](docs/adr/0069-private-spaces-limits-and-login-for-the-public-demo.md).
How to host your own: [docs/deploy.md](docs/deploy.md).

## Known limits

- It cannot read scanned pages, photos, Word or Excel files, and it cannot count across a whole document.
- The sentence check is a hint, not proof. It misses some wrong sentences and flags some right ones.
- The local model on a laptop CPU is slow (see the times above).
- The API runs as one process, because live answers are kept in memory.
- Badly misspelled questions and pages of meaningless text can lead to wrong answers
  ([#248](https://github.com/mehedi-hridoy/evidence-rag/issues/248)).

## What is next

- **Better search across languages** ([#210](https://github.com/mehedi-hridoy/evidence-rag/issues/210)).
- **People checking the test sets** and the grades of the second model.

## Contribute

Bug reports, questions and small fixes are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the setup, the
checks and issues that make a good start. The test suite needs no model and no API key.

To understand the project first, read [the architecture](docs/architecture.md), [the decisions](docs/adr/README.md),
[the requirements](docs/PRD.md) or [the write-up](docs/launch/writeup.md).

## License

The code is under the [MIT license](LICENSE). The Wikipedia texts in `corpus/bangladesh-wiki/` and
`samples/documents/` and the quotes in
`golden/bangladesh-wiki/` are under [CC BY-SA 4.0](corpus/bangladesh-wiki/LICENSE).
