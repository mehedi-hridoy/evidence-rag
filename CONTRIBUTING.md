# Contributing

Thank you for looking. A clear bug report helps as much as code.

## Set up

You need Docker, [uv](https://docs.astral.sh/uv/), Node 20.9 or newer (CI uses 22) and
`pdftotext` (`sudo apt install poppler-utils`, or `brew install poppler`).

```bash
docker compose up -d db                      # PostgreSQL on localhost:5434
cd backend
cp .env.example .env                         # points at that database
uv sync
uv run evidencerag migrate
EVIDENCERAG_EMBEDDER=fake uv run uvicorn evidencerag.interfaces.api.app:create_app --factory --reload
```

In a second terminal:

```bash
cd web && npm ci && npm run dev              # http://localhost:3000
```

This uses a fake language model and fake embeddings: everything works, but the answers are placeholders. For real
ones see [Run it](README.md#run-it-yourself).

## Checks

Run these before you open a pull request. CI runs them too.

```bash
# in backend/ (tests create and drop their own databases)
uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports && uv run pytest -q

# in web/
npm run lint && npx tsc --noEmit && npm test && npm run build
```

If you change the API, run `npm run gen:api` in `web/` and commit the result. The browser tests
(`npm run test:e2e`) need the API and the pages running.

## Rules that reviews look at

- **Layers.** `domain <- core <- adapters <- services <- interfaces`. `core` does no input or output.
- **Plain SQL and no RAG framework.** Libraries are fine where writing it again teaches little.
- **Decisions first.** A new library, a schema or API change, or a changed behaviour needs a decision record in
  `docs/adr/` ([template](docs/adr/0000-template.md)). An accepted record is never edited; a new one replaces it.
- **Measure search changes.** Compare with the current default on the same questions and report the interval, also
  when it shows no gain. Never tune on the test split.
- **Tests.** A fix comes with a test that failed before it.
- **Words in the app** are short and plain.

## Branches and pull requests

1. Fork, and branch from `dev`.
2. Open the pull request into `dev`, and link the issue. The template asks what, why and how you tested it.
3. A pull request is squash-merged once it is reviewed and CI is green.

`dev` goes to `qa` for checking and then to `main`, which is production
([ADR-0022](docs/adr/0022-branching-and-promotion.md)). Contributors only need `dev`.

## Where to start

Comment on an issue before you start, so that nobody does it twice. An `Owner: agent` line is about how the
maintainer plans work; you can still take the issue.

| Issue | What | You need |
|---|---|---|
| [#244](https://github.com/mehedi-hridoy/evidence-rag/issues/244) | Small leftovers, such as a command to show a hidden test collection again | Python, SQL |
| [#240](https://github.com/mehedi-hridoy/evidence-rag/issues/240) | The results page does heavy work on the server's event loop | Python, asyncio |
| [#208](https://github.com/mehedi-hridoy/evidence-rag/issues/208) | Skip the English reranker for Bangla text | Python; a decision record |
| [#234](https://github.com/mehedi-hridoy/evidence-rag/issues/234) | Measure whether headings help the sentence check | Python, patience with data |
| [#210](https://github.com/mehedi-hridoy/evidence-rag/issues/210) | Search each language on its own and merge | Python; a measured comparison |

If you read Bangla, checking questions in `golden/bangladesh-wiki/` is valuable: no person has reviewed them yet.

New to the code? Read [docs/architecture.md](docs/architecture.md), then
[engine.py](backend/src/evidencerag/services/engine.py), where a question becomes an answer.

AI coding tools are fine; this project uses them. You are responsible for what you send: understand it, test it, and be
ready to explain it in the review.

## Reporting a problem

Say what you did, what you expected and what happened, and add the `X-Request-ID` response header if you have it. Do not
attach private documents or API keys. For a security problem, do not post the details in a public issue; open one that
only asks for a private way to report it.
