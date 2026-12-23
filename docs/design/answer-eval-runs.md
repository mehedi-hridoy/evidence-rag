# Design brief: answer-level evaluation runs (Phase 6 blocker)

Decision records: ADR-0040 (eval runs), ADR-0041 (local LLM runtime and pins), both Accepted by the user on 2026-12-15. Closes #123, #124, #125. Builds on ADR-0028, -0033, -0038, -0039, ADR-009/010.
User decisions (2026-12-14): no paid APIs (all LLM roles local, ADR-0041); corpus B = English + Bangla incl. cross-language questions; abstention = whole answer equals the fixed phrase; cap 200 uncached calls per run (about 3 h measured). 2026-12-15: Ollama approved, 4B generator quality-first for chat, thinking off for every role (`reasoning_effort: "none"`).

## Decisions in one line each
1. **Opt-in = run mode, not config.** `runs.mode` `retrieval|answer` (migration 0010). The config already holds `model`, `temperature`, `max_output_tokens`. An answer run requires `model`. Resume refuses a mode mismatch.
2. **Verifier identity = optional `verify` block** in `config_hash`: `{kind: nli|llm|fake, model (llm only), supported_threshold, misattributed_threshold (nli/fake only), multilingual?: {kind: mnli|llm|fake, ...}}`. Absent = no verification. English NLI only when the answer and all context chunks are `en`; any Bangla (incl. cross-language) -> `multilingual` sub-block (ADR-0041 §6); missing sub-block or `other` -> `error: unsupported_language`. Chat refuses configs with the block (422) until it honours it.
3. **One pipeline.** Answer runs use `engine.answer_once` plus a shared `services/verify.py::verify_answer`, which chat also uses. The retrieval-only path stays as is.
4. **Trace:** `generate` += `prompt_hash`, `text`. `verify` = identity + `error` + per-sentence `verdicts`. `cache_hit`/cost live only in `llm_calls`, so `det_hash` is equal under cache replay (the EVAL-14 test).
5. **LLM verifier:** one call per answer with `response_format` json_schema (constrained decoding on Ollama), semantic validation all-or-nothing, no retry, `VERIFY_PROMPT_VERSION`. Default model: Gemma 4 E4B (judge family; the generator is Qwen3.5-4B).
6. **Failures:** transient = item `failed` (re-run is cheap thanks to the cache). `parse_error`/`unsupported_language`/`length` = `done`, recorded. 5 consecutive failures stop the run. `--max-llm-calls` (200) caps cache misses: a wall-time guard, about 2-5 h of local inference.
7. **Variance:** a distinct cache namespace per repeat (`variance:<tag>:<i>`), so variance runs replay too.
8. **Judges = metrics** over stored traces (`metric_values.params = {judge_model, rubric_version}`), never in `config_hash`. A judge refuses a run whose generator is from the same family.
9. **Abstention:** normalised whole answer equals one of `ABSTAIN_PHRASES`; `bn` = "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।". Answer language = question language. Phrase plus other text = answered. Dialect variety is an input concern (golden `register` tag), not a detector concern.
10. **Cross-language reporting:** retrieval metrics per query-lang x doc-lang cell; abstention and verdict metrics per question language and `register`; n per cell.

## Where it lives (layers: domain <- core <- adapters <- services <- interfaces)
| Layer | File | Change |
|---|---|---|
| domain | `domain/pipeline.py` | `_normalize_verify`, `VerifyConfig`, `ParsedConfig`/`ChatConfig` carry `verify: VerifyConfig \| None` |
| domain | `domain/verification.py`, `domain/answer.py` | `LlmCallRecord`, `VerifyOutcome`; port returns `VerifyOutcome`; `ABSTAIN_PHRASES`, `LLM_SEED` |
| core | `core/llm.py`, `adapters/llm/*` | `complete(..., response_format=None)`; adapter sends `reasoning_effort` from settings (default `"none"`); cache key includes both only when set; namespace `provider:runtime_id`; `LLM_SEED = 42` |
| domain | `domain/trace.py` | `GenerateStage.prompt_hash/text`, `VerifyStage.thresholds/prompt_version/error/verdicts` (emit only when set) |
| core | `core/verification_llm.py` (new) | prompt builder + strict parser (pure) |
| core | `core/evaluation/answer_metrics.py` (new), `core/language.py` (new) | abstention, claim/citation counts, abstention P/R; `text_language` |
| adapters | `adapters/verifiers/llm_verifier.py` (new), `factory.py`, `verifier.py` | `LlmVerifier`; `make_verifier(cfg: VerifyConfig, ...)`; `identity` on every verifier |
| adapters | `adapters/storage/traces.py`, `migrations/0010_run_mode.sql` | `runs.mode`; `complete_item(..., llm_calls=())` |
| services | `services/verify.py` (new), `engine.py`, `conversations.py`, `runs.py`, `metrics.py`, `run_reports.py` | shared verify, `Answered.cache_hit`, answer path, answer metrics |
| interfaces | `interfaces/cli_runs.py`, runs router (read) | `--answer`, `--max-llm-calls`, variance flags; `mode` in run JSON |

## Signatures
```python
# domain
@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyConfig: kind: Literal["nli","llm","fake"]; model: str | None = None
    supported_threshold: float | None = None; misattributed_threshold: float | None = None
@dataclass(frozen=True, slots=True, kw_only=True)
class LlmCallRecord: stage: str; model: str; prompt_hash: str; input_tokens: int | None
    output_tokens: int | None; ms: float; cost_usd: float | None; cache_hit: bool
@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyOutcome: verdicts: tuple[Verdict, ...] | None; error: str | None; call: LlmCallRecord | None
class Verifier(Protocol):
    name: str
    identity: Mapping[str, Any]   # {verifier, model, revision, thresholds | prompt_version}
    async def verify(self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]) -> VerifyOutcome: ...
# core/verification_llm.py
VERIFY_PROMPT_VERSION = 1
def build_verify_prompt(claims: Sequence[Claim], chunk_ids: Sequence[ChunkId], texts: Mapping[ChunkId, str]) -> tuple[Message, ...]
def parse_verify_response(text: str, claims: Sequence[Claim], chunk_ids: Sequence[ChunkId]) -> list[Verdict]  # raises VerifyParseError
# core/evaluation/answer_metrics.py
def is_abstention(text: str) -> bool  # strip markers, casefold, collapse whitespace, trim quotes/punctuation, in ABSTAIN_PHRASES
def claim_counts(verdicts: Sequence[Mapping[str, Any]]) -> dict[str, int]   # total + one per VERDICT_LABELS
def citation_counts(text: str, n_context: int) -> tuple[int, int]            # (markers, unresolved)
def abstention_pr(rows: Sequence[tuple[bool, bool]]) -> AbstentionPR         # (answerable, abstained) -> p, r, tp, fp, fn, n
# core/language.py
def text_language(text: str) -> Literal["en", "bn", "other"]  # Bengali-block letters >= 30% -> bn; route on answer + every context chunk
# services
async def verify_answer(verifier: Verifier, text: str, chunks: Sequence[ContextChunk], *, timeout_s: float, log_extra: Mapping[str, str] | None = None) -> VerifyResult  # VerifyResult(stage: VerifyStage, verdicts: tuple[Verdict, ...] | None, call: LlmCallRecord | None, error: str | None); raises VerifierUnavailable (services/errors.py) on timeout/exception; parse_error is a result (verdicts None, call kept); no claims (no chunks, empty text, abstain phrase) -> claims=0, verdicts=(), no call
async def start_run(..., mode: Literal["retrieval","answer"] = "retrieval", question_ids: Sequence[str] | None = None) -> RunId
async def execute_run(..., mode=..., engine: EngineDeps | None = None, verifier: Verifier | None = None, max_llm_calls: int = 200) -> RunOutcome
```

## Data flow (answer run, per pending question)
1. `ChatConfig.from_body(body)`. Check `mode`, the verifier's `identity` against the `verify` block, and the cost estimate (`pending x (1 + [top-level or multilingual kind == "llm"])` <= cap, an upper bound), else `RunMismatch` / `CostCapExceeded` (CLI exit 2).
2. `answer_once(deps, origin="eval", history=())` with `deps.llm = CachedLLMClient(inner, store, namespace=<provider ns>[|variance:T:i])`. Retryable `LLMError`: 2 retries (2 s, 8 s).
3. If a `verify` block is present and the answer has context chunks: `text_language` over the answer and context chunks picks the verifier, then `verify_answer(..., timeout_s=settings.eval_verify_timeout_s)`. The abstain phrase and `no_context` give `claims=0`, `verdicts=[]` and no call.
4. `build_trace(origin="eval", ..., generate=<+prompt_hash,text>, verify=...)`. Then one txn: `complete_item(trace, llm_calls=[generate, verify?])`.
5. On an `Exception`, `fail_item` with `"<code>: msg"`; 5 consecutive failures or the cap reached: break, run `incomplete`.
6. Afterwards `metrics` computes answer values per trace (ADR-010). Retrieval metrics still skip unanswerable questions.

Error surfacing: `invalid_pipeline_config` (bad `verify` block; chat with block), `run_mismatch` (mode/namespace/verifier identity), `cost_cap_exceeded` (CLI, new `ServiceError`). Per-item errors: `llm_timeout|llm_rate_limited|llm_provider_error|llm_bad_request|verifier_unavailable|<ExcName>`.

## Metrics (per trace in `metric_values`, `ANSWER_METRIC_VERSION = 1`)
`abstained` (0/1, all questions); `claims_total`, `claims_{supported,misattributed,unsupported,uncited}` (NULL when no verify or `error`); `verify_parse_error` (0/1); `citations`, `citations_unresolved`.
Run report: abstention P/R with tp/fp/fn and n (EVAL-10), verdict distribution micro over claims and macro supported-share per answerable question, parse-error rate, `length` count. Judges (follow-up) write `judge_correctness` (1/0.5/0) and `judge_faithfulness` (1/0) with params `{judge_model, rubric_version}`, so the same report and compare (EVAL-11) pick them up.

## Work split
Core-list (PRD §3 rule 3; waiver of 2026-12-12 lets agents write them, PR must say so; the user may take any): `core/verification_llm.py` (claim/citation logic), `core/evaluation/answer_metrics.py` (metrics), the executor answer loop in `services/runs.py` (run executor). Agent: everything else (domain types, migration, adapters, factory, shared verify, chat wiring, CLI, report plumbing, fixtures).

## Issues in build order
0. **(S) #136 Local LLM runtime (ADR-0041).** AC: compose service `llm` (Ollama pinned by digest); `deploy/llm/models.lock` + Modelfiles; setup script checks bytes + sha256, writes `num_thread` = physical cores, then `ollama create`; `response_format`, `reasoning_effort: "none"` and `LLM_SEED` through port and cache (unit test asserts the request body carries `reasoning_effort`); namespace setting; local timeouts 180/300 s; `max_concurrent_generations=2`, global message rate about 2/min; `llm`-marked smoke test: no `reasoning` content, generator answers with `[cN]` markers, verifier returns schema-valid JSON. **(S) #137 Bake-off** (ADR-0041 §7) right after, which updates the pins.
1. **(S) #125 `verify` config block + verifier identity.** AC: block normalized and validated (rejects `model` for nli, thresholds for llm, unknown kinds, `multilingual.kind` other than mnli/llm/fake); absent block keeps every existing hash (test with stored fixture hashes); chat with block -> 422; `identity` on all verifiers includes thresholds; env-built chat verifier reports env thresholds.
2. **(M) #123 single-call LLM verifier.** AC: pure prompt/parser with table tests (valid, wrong id set, bad evidence per label, fenced JSON, non-JSON); `LlmVerifier` makes exactly 1 call per answer (0 when all sentences are uncited) through the cache; chat logs `llm_calls.stage='verify'`; port returns `VerifyOutcome`; prompt-hash pin test with `VERIFY_PROMPT_VERSION`; settings warning removed.
3. **(S) #138 Shared `verify_answer` + `Answered.cache_hit`.** AC: chat `_verify` delegates; chat SSE/citations behaviour unchanged (existing tests green).
4. **(M) #124 answer mode in the executor.** AC: migration 0010; `--answer` run over the fake LLM writes `generate{text,prompt_hash}` + `verify{verdicts,...}` + `llm_calls` rows in the item txn; resume after a crash mid-run completes only the missing items; a second identical run is 100% cache hits with equal `det_hash` per question; LLM error -> item failed, retry-failed fixes it; 5 consecutive failures -> `incomplete`; cap refusal and mid-run cap stop; mode/verifier mismatch -> `RunMismatch`; retrieval-only runs and the EVAL-13 gate unchanged.
5. **(S) #139 Answer metrics + report.** AC: per-trace values as above, idempotent backfill; abstention P/R with n on a fixture of answerable and unanswerable questions; run detail API shows `mode` and the answer block only for answer runs; compare refuses answer metrics against a retrieval run.
6. **(S) #140 Variance mode (EVAL-14).** AC: N runs over a seeded sample of K; fresh calls on the first execution, replay on re-execution of the same tag/repeat; namespace recorded and checked on resume.
7. **(M, follow-up) #141 Judges EVAL-7 + kappa tooling EVAL-8**, then **(S) EVAL-9 claim-labelling export** (claims with verdicts to CSV, P/R per outcome from labels). Separate briefs.

## Risks and QA focus
- Hash stability: every existing stored config and trace `det_hash` is unchanged (fixture of current bodies and hashes).
- Replay exactness: a counting fake inner LLM; run twice; 0 inner calls the second time; `det_hash` equal; `llm_calls.cache_hit` true.
- Crash semantics: BaseException mid-generation leaves the item pending, no orphan `llm_calls` (same txn); the cached response is reused on resume.
- Parser adversarial cases: duplicate ids, extra ids, `evidence` pointing at a non-context chunk, labels in other case, trailing prose.
- `is_abstention`: phrase with markers, quotes, trailing period, extra sentence (must be false), `no_context`.
- Cost cap counts only cache misses; variance namespaces never collide with the default.
- Concurrency: the advisory lock still prevents two runners; the engine uses pool connections besides the locked one (pool exhaustion under `db_pool_max`).

## Bangla support (corpus B is English + Bangla)
Everything language-dependent, in build order. Core-list items are marked (C); the waiver applies.
1. **(S, C) #131 BM25 tokenizer, done in #133.** NFKC kept; a token starts with a letter or digit and keeps combining marks (Mn/Mc) and ZWJ/ZWNJ inside; danda splits; `TOKENIZER_VERSION` 2. Follow-up #134 (single-regex speedup, nukta test).
2. **(S, C) #132 `split_sentences`, done in #133.** Danda `।` and `॥` are terminals. AC: Bangla paragraph splits correctly; English cases unchanged; verdict offsets correct.
3. **(S, C) #142 `core/language.py::text_language`** (script ratio) + `ABSTAIN_PHRASES["bn"]` + a prompt line: "answer in the question's language; if not found reply exactly <phrase in that language>". AC: `is_abstention` true for either phrase, false for mixed text; `core/verification.py` skips every phrase in `ABSTAIN_PHRASES`, not only the English one.
4. **(S) #143 e5 and chunker check.** Smoke test: a Bangla query ranks its Bangla passage above distractors (multilingual-e5 is XLM-R-based; CC100 has `bn`). Chunk boundaries never split a grapheme cluster (snap to whitespace). Record Bangla tokens-per-char for the latency budget.
5. **(S) #144 Parser guard.** NFC on extracted text; detect legacy Bijoy/SutonnyMJ-encoded PDFs (Latin mojibake where Bangla should be) and reject with a clear error. Corpus B must be Unicode sources.
6. **(M) #145 Multilingual verifier `kind: mnli`** (mDeBERTa, pinned rev, `id2label` asserted at load) + routing in `verify_answer`. AC: answers or contexts containing Bangla never reach the English NLI; trace records `language` + `context_languages`; EVAL-9 on about 50 hand-labelled Bangla and cross-language claims compares `mnli` with `llm`, and the winner becomes the `multilingual` kind in the eval configs. Chat (env-based) gains a multilingual verifier setting, `mnli` for chat (ADR-0041 §8).
7. **(S) Bangla stopwords** `bm25_stopwords: "bengali"` (pinned MIT list, e.g. stopwords-iso). A new enum value keeps existing hashes. Only if the BM25 bake-off shows a gain.
8. **(M, user) #146 Golden set B** with `language` (query) and `register: standard|colloquial|dialect` fields; EN, BN and cross-language (EN<->BN) questions; >= 15% unanswerable per query language; colloquial/dialect variants of some standard questions. Golden schema + loader accept the new fields (agent, S). Reports split per query-lang x doc-lang and per register, with n.
9. **(S) #147 UI.** Bangla-capable font stack (Noto Sans Bengali), `lang` attribute per message, line-height. No RTL. Sentence offsets: Bangla is BMP, so UTF-16 indices equal code points.
