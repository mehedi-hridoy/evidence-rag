# Golden set A v1 (`v1.jsonl`)

Frozen 2026-12-19, refrozen after PR review (sha256 `d31713637a64b386ef32716583bce1142ceaa276e5033587b73ef6262a5bc77a`, pinned by a test). 60 questions over corpus A (FastAPI docs `0.165.0`, commit `05e6df7e906c3decba377c37548019973f40bf15`, `docs/corpus/fastapi.md`). Any edit means a new version (EVAL-4).

## Provenance (read this first)

**This set is agent-curated, not human-curated.** ADR-0023 planned "agent drafts, user curates" and made unanswerable questions and blind rewrites user-only. On 2026-12-19 the user delegated the whole curation to the agents ("from now don't wait for any of my decision. let's agent handle everything"). So every step below was done by an agent, and no human has reviewed any question, answer or quote.

| Field | Value |
|---|---|
| Candidates drafted by | agent, `claude-sonnet-5-5`, 2026-12-12 (`drafting/`) |
| Curated, blind-rewritten and unanswerables written by | agent, `claude-sonnet-5-5`, 2026-12-19, under the user's delegation |
| `drafted_by` in the file | `agent` for all 60 (the 10 unanswerables are agent-authored too; `curate.py` was changed to write `agent` instead of `user`) |
| `edited: true` | 22: the 20 blind rewrites (of which fa-014 and fa-053 also had their reference answer trimmed to what the quote supports), plus fa-044 and fa-072 (question reworded) |

Limits this puts on the set (ADR-0023 "Core risk" applies in full):

- The same model family drafted the questions, chose the evidence, rewrote the paraphrases, wrote the unanswerables and will likely generate and judge answers. Scores can be inflated by that correlation. The ADR-0023 rule 8 bias check (overlap and Hit@B split by `drafted_by` and `edited`) cannot separate "user" from "agent" here: all 60 are `agent`, so only `edited` still splits the set.
- "Blind" rewrites are blind only in the sense that the curator rewrote from the question and answer alone, before reading the evidence of that item. It is not independent: the curator is the drafting model, and while reading the sheet it had already seen the evidence of 7 of the 24 items (fa-002, 006, 012, 014, 017, 023, 028) before rewriting them. Those 7 rewrites are the least blind. Lexical overlap with the evidence is therefore likely higher than for human-written questions.
- Nobody verified the answers against the source except the agent (the verbatim and unique-resolution checks below are mechanical and do hold).
- Unanswerable questions were chosen by absence from the corpus, not by a human's sense of what users ask.
- Revisit when a human can review: bump to `v2` with the human edits; do not edit `v1` in place.

## Counts

| Type | Total | dev | test | paraphrased |
|---|---|---|---|---|
| direct | 29 | 17 | 12 | 9 |
| multi_passage | 9 | 5 | 4 | 4 |
| condition | 12 | 7 | 5 | 7 |
| unanswerable | 10 | 6 | 4 | 0 |
| **all** | **60** | **35** | **25** | **20** |

Unanswerable is 16.7% (at least 15% required), paraphrased 33% (at least 20% required). Split per ADR-0024 (`assign_splits`): exact 60/40 within each type, identical when the question order is reversed (checked). fa-005 was retyped from multi_passage to direct on review, because its second quote alone answers it. Multi-passage weakness: 8 of the 9 multi_passage items take both quotes from one document, 5 of them within 130 characters of each other (fa-014, 028, 034, 045, 050), and only fa-086 spans two documents, so the stratum barely tests retrieval across documents. Answerable questions by section: tutorial 20, advanced 13, how-to 6, root 6, deployment 4, reference 1. The stub sections (about, learn, resources) have no question: they hold almost no facts.

## Unanswerable method

Ten questions a FastAPI user could plausibly ask whose answer is not in the pinned corpus. For each, the key terms were searched case-insensitively over all of `corpus/fastapi` (159 files, release notes included) with `grep -rhiE`, and only questions with no relevant hit were kept. Search terms (hits):

| id | Topic | Terms searched |
|---|---|---|
| ua-001 | gRPC service | `grpc` (0), `protobuf` (1, only the OTLP telemetry endpoint). Near-miss: OTLP in `advanced/opentelemetry.md` |
| ua-002 | SAML single sign-on | `saml` (0). Near-miss: OpenID Connect, OAuth2 (`tutorial/security/index.md`) |
| ua-003 | HTTP/3 and QUIC | `http/3` (0), `http3` (0), `\bquic\b` (0). Near-miss: Hypercorn HTTP/2 and Trio (`deployment/manually.md`) |
| ua-004 | multi-tenancy, schema per customer | `tenan` (0) |
| ua-005 | circuit breaker or retries on downstream calls | `circuit.breaker` (0), `tenacity` (0). Near-miss: the SSE `retry` field (`tutorial/server-sent-events.md`), a client reconnect interval, not downstream retries |
| ua-006 | Memcached response caching | `memcache` (0). Near-miss: CORS preflight cache and dependency `use_cache` |
| ua-007 | load testing with Locust | `locust` (0), `load.test` (0) |
| ua-008 | Elasticsearch indexing and search | `elasticsearch` (0), `opensearch` (0) |
| ua-009 | fastapi-users registration | `fastapi-users` (0) |
| ua-010 | Terraform provisioning | `terraform` (0), `pulumi` (0) |

Topics that looked unanswerable but were not used because the corpus does mention them: Celery, Redis, Alembic, Prometheus-adjacent OpenTelemetry (`advanced/opentelemetry.md`), rate limiting (only changelog lines about GitHub API limits, so skipped as too ambiguous). Limit: absence by grep of the key terms, not a full read of the corpus.

## Validation done

- `curate.py freeze` parsed the sheet and loaded every record with the project loader.
- Reference answers were checked against their quotes on review: where an answer said more than its quote, the quote was extended verbatim (fa-002, 012, 028, 030, 042, 052, 055, 065, 068; `drafting/candidates.jsonl` evidence updated) or the answer trimmed (fa-072).
- Every evidence quote (68 quotes on 50 answerable questions) is verbatim in its corpus file, and resolves to exactly one span in the output of the markdown parser through `core.evaluation.resolve.resolve` (no `EvidenceNotFound`, no `AmbiguousEvidence`).
- `tests/unit/test_golden_drafting_candidates.py` confirms the candidate quotes are verbatim; the golden loader tests pass.

## Rejected candidates (40 of 90)

| Id | Reason |
|---|---|
| fa-001 | trivia, overlaps fa-002 |
| fa-008 | trivia, covered by fa-007 |
| fa-009 | trivial enumeration of one example |
| fa-013 | trivia (method name) |
| fa-016 | weak, duplicates fa-017 (status codes without a body) |
| fa-018 | trivia (class name), fa-019 kept instead |
| fa-021 | trivia (attribute description) |
| fa-022 | trivia (package name), same topic as fa-033, which is also dropped |
| fa-025 | trivia (install httpx) |
| fa-026 | trivia (pytest convention) |
| fa-027 | trivia (decorator name) |
| fa-029 | trivia and underspecified ("a request body") |
| fa-031 | evidence quote ("In those cases") does not contain the condition the answer states |
| fa-033 | trivia (python-multipart install note); the "why" half of the compound answer is only weakly supported |
| fa-036 | trivial counting of "once" |
| fa-040 | duplicate of fa-086 |
| fa-041 | trivia (class name) |
| fa-043 | near-duplicate of fa-042 |
| fa-046 | duplicate topic of fa-047 (request body limit) |
| fa-048 | marginal, same page as fa-047 |
| fa-051 | evidence is about response cookies and does not support the question (response_model filtering) |
| fa-056 | definition-only question, low value |
| fa-060 | overlaps fa-059 and fa-082 |
| fa-061 | answer names (Hypercorn, Daphne) are not in the evidence quotes |
| fa-062 | trivia (who builds FastAPI Cloud) |
| fa-063 | sponsor trivia |
| fa-064 | trivia (name of the TLS termination proxy) |
| fa-071 | underspecified ("one of these exceptions") |
| fa-073 | vague ("what does BackgroundTasks let you do") |
| fa-074 | stub section, trivia |
| fa-075 | stub section, trivia |
| fa-076 | stub section, trivia |
| fa-079 | near-duplicate of fa-078 |
| fa-080 | vague benchmark generality |
| fa-081 | duplicate of fa-059 (Uvicorn) |
| fa-082 | marginal, `fastapi run` is covered elsewhere |
| fa-085 | trivia (list of example settings) |
| fa-088 | trivia ("two") |
| fa-089 | trivia (AI skill) |
| fa-090 | trivia (editor extension), tooling detail |

## Reproduce

```
cd backend && uv run python ../golden/fastapi/drafting/curate.py freeze --force
```

`drafting/review.md` holds the filled sheet (decisions, rewritten questions, unanswerables).
