---
name: debug
description: Structured debugging session — reproduce, isolate, diagnose, and fix. Trigger with an error message or stack trace, "this works in staging but not prod", "something broke after the deploy", or when behavior diverges from expected and the cause isn't obvious.
argument-hint: "<error message or problem description>"
---

# /debug

Run a structured debugging session to find and fix issues systematically.

**Teach, don't fix core logic** (PRD §3, rule 3). For bugs in `core/` or other hand-written logic (parsers, chunkers, BM25, RRF, metrics, the orchestrator), guide the user to the root cause with questions, hypotheses and a failing test, and let them write the fix. You may fix boilerplate, configuration, tooling and test fixtures directly.

## Usage

```
/debug $ARGUMENTS
```

## How It Works

```
┌─────────────────────────────────────────────────────────────────┐
│                       DEBUG                                        │
├─────────────────────────────────────────────────────────────────┤
│  Step 1: REPRODUCE                                                │
│  ✓ Understand the expected vs. actual behavior                   │
│  ✓ Identify exact reproduction steps                             │
│  ✓ Determine scope (when did it start? who is affected?)        │
│                                                                    │
│  Step 2: ISOLATE                                                   │
│  ✓ Narrow down the component, service, or code path             │
│  ✓ Check recent changes (deploys, config changes, dependencies) │
│  ✓ Review logs and error messages                                │
│                                                                    │
│  Step 3: DIAGNOSE                                                  │
│  ✓ Form hypotheses and test them                                 │
│  ✓ Trace the code path                                           │
│  ✓ Identify root cause (not just symptoms)                      │
│                                                                    │
│  Step 4: FIX                                                       │
│  ✓ Propose a fix with explanation                                │
│  ✓ Consider side effects and edge cases                          │
│  ✓ Suggest tests to prevent regression                           │
└─────────────────────────────────────────────────────────────────┘
```

## What I Need From You

Tell me about the problem. Any of these help:
- Error message or stack trace
- Steps to reproduce
- What changed recently
- Logs or screenshots
- Expected vs. actual behavior

## Output

```markdown
## Debug Report: [Issue Summary]

### Reproduction
- **Expected**: [What should happen]
- **Actual**: [What happens instead]
- **Steps**: [How to reproduce]

### Root Cause
[Explanation of why the bug occurs]

### Fix
[Code changes or configuration fixes needed]

### Prevention
- [Test to add]
- [Guard to put in place]
```

## Where to look in this project

- **Database:** `docker compose ps` and `docker logs evidencerag-db`. The app connects on port **5434** (set in `backend/.env`). A "password authentication failed" error on 5432 means it is hitting another Postgres.
- **Migrations:** `uv run evidencerag migrate` (run in `backend/`). A checksum mismatch means someone edited an applied migration.
- **API:** prefer reproducing in-process with FastAPI `TestClient` inside a pytest test. If you need the real server, the user runs `uv run uvicorn evidencerag.interfaces.api.app:create_app --factory --reload` in their own terminal (agents never leave it running), then `/api/v1/health` and the structured logs (keyed by request ID once PLT-3 lands).
- **Tests:** `uv run pytest -x -k <name>` to reproduce. Turn the reproduction into a failing test before fixing.
- **Recent changes:** `git log --oneline -15`, `git diff main...HEAD`, and `gh pr list --state merged`.
- **Static checks:** the same as CI: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, and `uv run lint-imports` (the layer rule).
- **Tracking:** if the bug needs its own work item, draft a GitHub issue (`gh issue create`). Show it to the user before creating it.

## Tips

1. **Share error messages exactly** — Don't paraphrase. The exact text matters.
2. **Mention what changed** — Recent deploys, dependency updates, and config changes are top suspects.
3. **Include context** — "This works in staging but not prod" or "Only affects large payloads" narrows things fast.
