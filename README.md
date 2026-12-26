# EvidenceRAG

**Ask questions about your own documents, and check every answer against the passage it came from.**

**[Open the live demo](https://evidencerag.vercel.app)** (no sign-up) ·
[API reference (Swagger)](https://petstore.swagger.io/?url=https://raw.githubusercontent.com/mehedi-hridoy/evidence-rag/main/docs/openapi.json) ·
[API status](https://evidencerag-api.onrender.com/api/v1/alive)

[![backend checks](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/backend.yml/badge.svg?branch=dev)](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/backend.yml)
[![web checks](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/web.yml/badge.svg?branch=dev)](https://github.com/mehedi-hridoy/evidence-rag/actions/workflows/web.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](backend/pyproject.toml)
[![Node 20.9+](https://img.shields.io/badge/Node-20.9%2B-5FA04E)](web/package.json)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![An answer with its sources by chapter and page, and the "How this was found" view: a strip of the whole document that shows which passages were read and why](docs/images/how-found.png)

Upload a PDF, Markdown or text file and ask, in English or Bangla. Each answer names the chapter and page it
used. **How this was found**, under the answer, shows which parts of your files were read, and why.

## The problem it works on

Most document chatbots fetch the few passages closest in meaning to the question. That fails at both ends:

- **A word that occurs once** in a long file hardly changes the meaning of its passage, so it is missed.
- **A topic with its own chapter** comes back as a few scattered pieces.

EvidenceRAG decides how much to read for each question: the passages that hold a rare word, the whole section
when the question is about one, then the closest in meaning, and the short gaps between them.

How often the needed text reached the language model:

| Question | Closest in meaning (the usual way) | With keyword search added | EvidenceRAG |
|---|---|---|---|
| A word that occurs once (120 + 120) | 0.23 / 0.33 | 0.71 / 0.68 | **1.00 / 1.00** |
| A whole section (28 + 60) | 0.21 / 0.28 | 0.26 / 0.35 | **0.93 / 0.96** |
| Ordinary questions (29 + 43) | 1.00 / 0.90 | 1.00 / 0.83 | 1.00 / 0.90 |

FastAPI docs / English and Bangla Wikipedia, about 2,000 passages each, same room for text (5,000 tokens) in
every column (the demo uses this; the local setup uses 1,000). The rules were tuned on these two collections. The
first two sets are generated: the rare words are ones that stand in a single passage, and section questions use the section's exact title. In files
without headings the section gain disappears (0.27 / 0.36).
[Method, intervals and limits](docs/experiments/2026-12-26-scope-search.md).

## How it works

```mermaid
flowchart LR
  F[File] --> P[Read text, chapters, pages] --> C[Cut into passages] --> V[(Vectors and text in PostgreSQL)]
  Q[Question] --> S[Search by meaning and by rare words]
  V --> S --> D[Decide how much to read] --> A[Language model writes, with citations]
  A --> K[Each sentence is checked against its passage] --> U[Answer]
```

| Written in this project | Done by an AI model |
|---|---|
| Reading files into chapters and pages, cutting them into passages | Turning text into vectors |
| Keyword search (BM25), rank fusion, choosing what to read | Making a follow-up question stand alone |
| Finding each citation's exact place in the file | Writing the answer from the chosen passages |
| Live streaming that resumes after a lost connection | Judging whether a passage backs a sentence |
| Test runs, metrics, confidence intervals | |

No RAG framework is used. Vectors are compared by pgvector inside PostgreSQL; everything after that is in
[core](backend/src/evidencerag/core), plain Python that can be read and tested alone. If the files do not hold the answer, the app says so.

## Where each part runs

| Part | Built with | Deployed on |
|---|---|---|
| Pages | Next.js, React, TypeScript | [Vercel](https://evidencerag.vercel.app) |
| API | Python, FastAPI | [Render](https://evidencerag-api.onrender.com/api/v1/alive) |
| Database | PostgreSQL with pgvector | Neon |
| Language model and vectors | Gemini online; Qwen and e5 when run locally | Google AI |
| Wake-up call every 10 minutes | A scheduled request, so the free API does not fall asleep | cron-job.org |
| Tests on every pull request | pytest, Vitest, Playwright | GitHub Actions |

All of it is on free plans, so the API has a tenth of a CPU and daily limits apply. Even so, in
[a live test](docs/adr/0072-longer-files-in-the-public-demo.md) a 21-page PDF was ready for questions 13 seconds after the
upload began, and the first words of an answer came after about 2 seconds. Each visitor gets a private
space without an account. **Files and questions go to Google, which may use them to train its AI: do not upload
anything private.** They are deleted after about a week, or 30 days if you sign in.

## What was optimised

| Problem | The simple way | What this project does |
|---|---|---|
| Finding the right text | Take the passages closest in meaning | Choose by rare word, section and meaning, then fill short gaps ([ADR-0070](docs/adr/0070-read-as-much-as-the-topic-needs.md)) |
| Reading a PDF on a tenth of a CPU | A PDF reader written in Python | PDFium, 8 to 29 times less CPU ([ADR-0071](docs/adr/0071-pdfium-for-pdf-text.md)) |
| Paying twice for the same text | Turn every upload into vectors again | Vectors are stored by the hash of the text and used again |
| A wrong "not found" | Refuse at once | Search once more, by keywords too, and in the language of the file ([ADR-0062](docs/adr/0062-a-second-look-before-refusing.md)) |
| The AI service is busy | Show an error | A second model takes over ([ADR-0066](docs/adr/0066-a-backup-model-for-chat.md)) |
| The free server falls asleep | The first visitor waits | A wake-up call every 10 minutes; the database may still sleep |

## Run it yourself

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 20.9 or newer. This uses a local model: no key, no
cost, and nothing leaves your computer. It downloads about 13 GB once.

```bash
git clone https://github.com/mehedi-hridoy/evidence-rag.git && cd evidence-rag
docker compose up -d --wait llm
(cd backend && uv sync && uv run evidencerag llm setup --only erag-qwen3.5-4b-q4km)
scripts/start.sh        # then open http://localhost:3000
```

[Other ways to run it, the API and your own evaluations](docs/guide.md) · [Put it on a server](docs/deploy.md)

## How it is built

Work goes from an issue to a design, a pull request with tests, a review, then `dev`, `qa` and `main`. Decisions are
[written down with their price](docs/adr/README.md), and [experiments that failed](docs/experiments/README.md) are
kept too. Much of the code was written with AI coding agents under review; their rules are in [CLAUDE.md](CLAUDE.md).

More: [architecture](docs/architecture.md) · [requirements](docs/PRD.md) · [contributing](CONTRIBUTING.md)

## Known limits

- Scanned pages, photos, Word and Excel files cannot be read.
- It cannot count or compare across a whole long document.
- The sentence check is a hint, not proof.
- The test sets are small, were written with AI, and no person has checked them yet.

## License

The code is under the [MIT license](LICENSE). The Wikipedia texts in `corpus/bangladesh-wiki/` and
`samples/documents/` and the quotes in
`golden/bangladesh-wiki/` are under [CC BY-SA 4.0](corpus/bangladesh-wiki/LICENSE).
