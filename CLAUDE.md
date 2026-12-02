# EvidenceRAG - working notes for Claude

Evidence-grounded RAG: FastAPI + Postgres/pgvector backend (`backend/`), docs in `docs/` (PRD, ADRs, experiments). Read `docs/PRD.md` by section (`grep -n` then a line range), never whole.

## Hard rules

- **Core logic is written by the user** (PRD §3 rule 3): chunking, BM25, vector search reference, RRF, metrics, statistics, span resolution, claim/citation logic, run executor, run comparison, conversation orchestrator, streaming event pipeline, parsers. Agents scaffold these (signatures, failing tests, brief) and review them; they never implement them.
- ADR before any significant decision (`docs/adr/`, see `.claude/skills/architecture`). Never edit an accepted ADR; supersede it.
- Layers: `domain <- core <- adapters <- services <- interfaces`; `core` has no I/O. Plain SQL (psycopg 3), no ORM, no RAG frameworks.
- Branches (ADR-0022): `dev` (default) -> `qa` -> `main` (production). Work branches come from `dev` and PR into `dev`. Promotions are merge commits, never squash. Promoting to `main` needs the user's go-ahead.
- Checks (in `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run lint-imports && uv run pytest -q`.

## The team (`.claude/agents/`)

| Agent | Model | Owns |
|---|---|---|
| product-manager | sonnet | requirements, feasibility, issues, scope, status |
| tech-lead | opus | design briefs, ADRs, code review, `lead-approved` label |
| senior-engineer | sonnet | implementation (non-core) and core scaffolds |
| qa-engineer | sonnet | test plans, test automation, bug hunting, gate checks |
| devops-engineer | haiku | branches, commits, PRs, CI, merges, deployment |
| mentor | sonnet | gate prep: quizzes the user on "Know" topics and their own code |

Subagents cannot call each other; the main session runs the pipeline and passes each agent's output to the next.

## Pipeline for one issue

1. **product-manager** - issue exists with acceptance criteria and `Owner:`.
2. **tech-lead** (design) - brief, plus ADR if needed. Skip for trivial changes.
3. **qa-engineer** (plan) - test list and fixtures.
4. **senior-engineer** - build or scaffold; the user writes core parts.
5. **qa-engineer** (break it, only for API, schema or concurrency changes) then **tech-lead** (review). On Request changes, the engineer fixes all findings at once and the tech-lead re-checks only the must-fix items (one round).
6. **devops-engineer** - commit, push, PR into `dev`, then merge once CI is green and `lead-approved`.

**Release:** devops promotes `dev -> qa`; qa-engineer verifies on `qa`; with the user's go-ahead devops promotes `qa -> main` and tags `vX.Y.Z`.

Before a phase gate, run **mentor** (PRD §3 rule 7).

## Token discipline

- **Right-size the pipeline.** Trivial (typo, config, docs, dependency bump): skip steps 2 and 3, go 4 then 6. Small and well-specified: skip step 2. Full pipeline only for new modules, schema or API changes.
- Run independent steps in parallel (e.g. 2 and 3 when the plan does not need the brief).
- Prompt agents with issue numbers, file paths and the previous agent's output, so they do not re-explore the repo.
- One issue per conversation: `/clear` after a PR merges. The issue, PR and this file carry the context.
- **One review round.** The tech-lead lists every finding in a single pass; the engineer fixes all of them at once. Re-review only when a must-fix was raised, and only those items.
- **QA break-it only for API, schema or concurrency changes.** Everything else relies on the engineer's tests plus tech-lead review.
- **No background processes** in any agent (see each agent's "Execution rules"). A blocked agent reports and stops; it never polls.
