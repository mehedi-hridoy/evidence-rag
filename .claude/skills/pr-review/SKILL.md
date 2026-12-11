---
name: pr-review
description: Senior-engineer review of an EvidenceRAG pull request or local diff against the PRD, ADRs and project rules, plus security, performance and correctness. Trigger with a PR number or URL, "review my PR", "review this before I merge", or "check my branch".
argument-hint: "<PR number, URL, branch, or file path>"
---

# /pr-review

Review the user's change the way a strict senior engineer would. **Review only: do not rewrite the user's core logic** (PRD §3, rule 3). Point at the problem, explain why it is a problem, and show at most a small illustrative snippet. The user writes the fix.

## Getting the change

- PR number or URL: `gh pr view <n>` and `gh pr diff <n>`, plus `gh pr checks <n>` for CI status. The GitHub connector works too.
- No argument: review the current branch against `main` (`git diff main...HEAD`), plus uncommitted changes.
- Read the linked issue (`gh issue view <n>`) to know what the PR claims to deliver.

## Project rules (check every PR)

1. **Linked issue:** the PR body says `Closes #N`, and the branch name contains the issue number. Requirement IDs (ING-2, RET-1, …) are cited where relevant.
2. **Three things shipped** (rule 1): an implementation, tests that prove it, and evidence that it is worth having (an experiment log entry or an observable behaviour).
3. **ADR before code** (rule 2): a significant decision in the diff has an ADR in `docs/adr/`. An accepted ADR is never edited, only superseded.
4. **Layer rule:** `domain ← core ← adapters ← services ← interfaces`. `core` has no I/O (no DB, network, filesystem or clock). Routers stay thin: validate, call a service, map the result.
5. **No forbidden dependencies:** no LangChain, LlamaIndex, Haystack or similar, and no ORM. Any new dependency in `pyproject.toml` needs a reason.
6. **SQL:** plain psycopg 3, always parameterised (never f-strings or `%` formatting into SQL), and identifiers through `psycopg.sql.Identifier`. Transactions are explicit where several writes must succeed together.
7. **Migrations:** new numbered file `NNNN_name.sql`. An existing migration is never edited (the runner checks checksums).
8. **Errors:** API errors use the one envelope `{"error": {"code", "message", "retryable"}}` with the right status code. No stack traces leave the server (PLT-4).
9. **API conventions:** under `/api/v1`, cursor pagination (never offset), and `Idempotency-Key` where the PRD requires it.
10. **Determinism:** anything evaluation touches is reproducible: pinned versions, seeded randomness, and hashed configs. A chunker change that can alter output must bump that module's `VERSION`, or `config_hash` silently reuses the old build (ADR-0027).

## General review dimensions

- **Correctness:** edge cases (empty input, Unicode, very large files), off-by-one errors in character offsets (citations depend on `start_char`/`end_char`), error propagation, and async misuse (blocking calls inside `async def`).
- **Security:** injection, path traversal in uploads, secrets in code or logs, unbounded uploads.
- **Performance:** N+1 queries, loading whole tables, O(n²) in ingestion or retrieval hot paths, missing indexes for new queries.
- **Tests:** unit tests for pure `core` logic, and integration tests (`@pytest.mark.integration`) against real Postgres for adapters and services. Tests check behaviour rather than restating the implementation. See the `testing-strategy` skill.
- **Readability:** naming, function size, and comments that explain *why* for non-obvious logic.

## Output

```markdown
## Review: <PR title> (#N)

**Summary:** 1–2 sentences on what the change does and its overall quality.

### Must fix
| # | File:line | Issue | Why it matters |

### Should fix
| # | File:line | Issue | Why it matters |

### Questions to answer out loud (rule 7)
- Concept questions this PR touches that the user should be able to explain.

### What's good
- Specific positives.

**Verdict:** Approve | Request changes
```

Rank the issues by severity. Do not pad the review with nitpicks: if the PR is clean, say so.
