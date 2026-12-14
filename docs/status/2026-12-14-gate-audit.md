# Gate audit, 2026-12-14

Evidence base: `origin/dev` log, `gh issue/pr list`, `docs/experiments/` (contains only README.md), `golden/` (only `fastapi/drafting/candidates.jsonl`, 90 agent drafts, no frozen `v1.jsonl`), `grep xfail` (no live xfail marks remain; matches are docstrings only), CLI (`run` command exists in `interfaces/cli_runs.py`).

## 1. Gate table

| Phase | Gate item | Status | Evidence |
|---|---|---|---|
| 1 | Upload works via API | met | `tests/integration/test_upload_api.py`, #34, #87 |
| 1 | Golden set A frozen | **missing** | no `golden/fastapi/v1.jsonl`; only 90 drafts (#98); #14, #16, #18, #32 open |
| 2 | Baseline reproduces bit-for-bit | partial | executor + resume built (#90), unit determinism tests; the gate test (same config twice, fresh vs resumed, traces identical) does not exist (#51 open) |
| 2 | Baseline report (n, theta sensitivity) | missing | `docs/experiments/` empty; `test-report.md` lists #51 open |
| 3 | Ask, stream, cite, persist, reload | met | `tests/integration/test_chat_gate.py` (#103), Playwright e2e (#114) |
| 4 | Every change has a paired comparison | **missing** | compare API+stats built (#97, ADR-0036) but no report for BM25/RRF (#96), structure chunker (#106), reranker (#105); needs frozen golden set |
| 4 | WB-8 CI retrieval regression gate | missing | workflows: backend, web, promotion-guard only |
| 5 | Query rewrite measured | missing | rewrite built (#109); no experiment |
| 5 | Cancel and disconnect tested | met | `test_chat_attacks.py`, `e2e/stop.spec.ts`, regenerate (#112) |
| 5 | Reconnect/replay | met (verify) | ADR-0031, SSE replay in #89 |
| 6 | Abstention (ANS-2) | partial | `ABSTAIN_PHRASE` in `services/engine.py`; no EVAL-10 abstention P/R measured, no unanswerable questions labelled |
| 6 | Claims + NLI/LLM verifier (ANS-3..5) | met | `core/verification.py`, `adapters/verifiers/entailment.py` (#115) |
| 6 | Judges (WB-6, EVAL-7) | missing | no `judges.py` |
| 6 | Judge kappa >= 0.6 (EVAL-8) | missing | needs 60 hand-labelled answers; human |
| 6 | Corpus B results | missing | no second corpus, no report |
| 7 | Runs, compare, trace viewer UI | met | `web/app/workbench/*`, #95, `e2e/workbench.spec.ts` |
| 7 | Promote chat turn (WB-5) | met | `services/drafts.py`, `POST /traces/{id}/promote`, migration 0008. Check a UI button exists. |
| 7 | Any chat answer traced | met | trace links in chat (#94), WB-4 |
| 7 | Long-context test + crossover curve (WB-7) | missing | nothing in src/docs |
| 8 | Deploy, access key, rate limits, TLS | met (code) | #99, #107, #108, `docs/deploy.md` |
| 8 | Security audit | met | #116-#120; no xfail left |
| 8 | Test report, write-up draft | partial | `docs/launch/test-report.md`, `writeup.md` are drafts with no measured results |
| 8 | Public instance live | missing | no URL anywhere |
| 8 | Write-up published | missing | draft only; needs numbers from the missing experiments |

Doc debt: ADR-0037/0038/0039 exist only on PR #110 (`docs/adr-launch`), not on dev, yet #105, #115 and #108 cite them.

## 2. Remaining work (priority order)

| # | Title | Acceptance criteria | Owner | Size | Depends on |
|---|---|---|---|---|---|
| 1 | [DOC] Merge ADR-0037..0039 and the PRD edit (PR #110) | ADRs on dev; PRD edit matches; links from #105/#115 resolve | agent | S | none |
| 2 | [EVAL-2] Curate golden questions A to 60 (incl. unanswerable) | user accepts/edits/rejects the 90 drafts; >= 60 kept; unanswerable and multi-chunk strata present; evidence quotes resolve | user (judgment); agent preps review list | M | none |
| 3 | [EVAL-4] Freeze golden set A v1 | `golden/fastapi/v1.jsonl` committed; dev/test split deterministic (ADR-0024); loader rejects edits (hash check); closes #14 #16 #18 #32 | agent | S | 2 |
| 4 | [EVAL-13] Determinism gate test + baseline report | same config twice and fresh vs resumed give identical traces (excl. ms/timestamps); `docs/experiments/baseline.md` with n and theta sensitivity | agent | S | 3 |
| 5 | [EVAL-11] Paired comparisons for BM25, RRF, structure chunker, reranker | one report per change in `docs/experiments/`; paired bootstrap CI + McNemar; dev split only; verdict stated per EVAL-12 | agent | M | 4 |
| 6 | [WB-8] CI retrieval regression gate | workflow runs deterministic metrics on a fixed subset; fails on a seeded regression; no LLM calls | agent | M | 4 |
| 7 | [CHAT-2] Measure query rewrite | paired report rewrite on/off on a follow-up question subset; cost in tokens | agent | S | 3 (needs follow-up questions in set) |
| 8 | [EVAL-10] Abstention measurement | precision/recall of abstain on unanswerable questions in a run report; fixed phrase asserted | agent | S | 3 |
| 9 | [WB-6] Judges (correctness, faithfulness) via LLMClient | fixed rubrics, pinned model, cached (EVAL-14), off in CI; runs on a run and stores verdicts | agent | M | 3 |
| 10 | [EVAL-8] Judge validation: 60 hand labels + Cohen's kappa | labels file; kappa reported with n and CI; kappa >= 0.6 or judge marked untrusted | user (labels); agent (kappa script) | M | 9 |
| 11 | [EVAL-9] Verifier validation vs hand labels | verifier accuracy reported on labelled claims | user + agent | S | 10 (reuse labels) |
| 12 | [ING-7] Corpus B + golden B + results | second corpus pinned; >= 30 questions; baseline vs best config table | user (labels) + agent | L (split into 3) | 5 |
| 13 | [WB-7] Long-context experiment | full-context vs retrieval at several corpus sizes; crossover curve with cost and latency; `docs/experiments/` | agent | M | 3, 12 |
| 14 | [WB-5] Promote button in trace viewer UI (only if missing) | button on chat trace; 409/200 idempotent state shown; e2e test | agent | S | none |
| 15 | [PLT-6] Deploy public instance | HTTPS URL up; access key on; health 200; smoke script passes against it | user (host/domain/secrets) + agent | M | 1 |
| 16 | [DOC] Publish write-up with measured numbers | write-up cites reports 4-13; test-report rows updated; link in README | agent draft, user approves | S | 5, 10, 13, 15 |

Cut order if time slips: 13 (stretch), 12 scope reduced to 30 questions, 11, 7. Never cut 3, 4, 5, 10, 15.

## 3. Tracker hygiene

| Item | Action | Reason |
|---|---|---|
| PR #110 | Merge (or rebase and merge) | ADRs cited by merged code are absent from dev |
| PR #121 | Review and merge or close | agent docs only; untracked `web/AGENTS.md` and `.vscode/` should be committed or ignored |
| PR #32, issues #14, #16, #18 | Keep until freeze; close all with the freeze PR | the only blocker for gates 1, 2, 4 |
| #51 | Keep; unblocked once #18 done | gate test |
| #19 (Phase 1) | Close after #18 | gate is the freeze |
| #53 (Phase 2) | Close after #51 | gate |
| #78 (Phase 3) | Close now | gate met by #103 and #114 |
| Phase 4-8 epics | Create (`epic`) after the user approves this list | none exist |
| `test-report.md` row for #51 | Update after #51 | stale |
| `.claude/worktrees/*` | Prune merged worktrees | clutter |

## 4. Next action

Parallel now: (a) merge PR #110 (devops); (b) item 2, user curates golden drafts (user), with an agent preparing a review sheet; (c) item 14 check/fix and item 15 prep (domain, host decision) as independent tracks. Everything measured is blocked on the freeze.
