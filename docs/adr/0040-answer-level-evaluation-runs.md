# ADR-0040: Answer-Level Evaluation Runs

- **Status:** Accepted (by the user, 2026-12-15); §11 partially superseded by ADR-0044 for run compare
- **Date:** 2026-12-14

## Context

Phase 6 ("Answer quality", gate: judge kappa >= 0.6, corpus B results in) needs runs that generate, verify and score answers. Today `services/runs.py` is retrieval-only: `_answer()` stops at the `context` stage. The chat path already generates (`services/engine.py`, `answer_once` exists "for evaluation"), verifies (ADR-0038 §6-7) and caches LLM responses (`CachedLLMClient`, `llm_cache`).

User decisions (2026-12-14): no paid APIs, so every LLM role (generator, LLM verifier, judges) runs on free local models (ADR-0041); corpus B is English **and Bangla**, and golden set B includes cross-language questions (EN over BN documents and the reverse; 2026-12-15); an answer abstains only when the whole answer is the phrase; the cap is 200 uncached calls per run.

Requirements: ANS-2 (fixed abstain phrase), ANS-4 (verdicts), EVAL-7 (judges), EVAL-8 (kappa on 60 answers), EVAL-9 (verifier P/R on 100 claims), EVAL-10 (abstention P/R, unanswerable = positive), EVAL-13 (deterministic stages bit-for-bit), EVAL-14 (stochastic stages through a response cache keyed by model, prompt and parameters; replay reproduces numbers; a flag bypasses the cache for variance). ADR-010: metrics are computed afterwards from stored traces. ADR-0028: immutable traces, `det_hash` drops timings. ADR-0039: new config features are optional blocks. Open gaps from ADR-0038 "Implementation status": #123 (LLM verifier makes ~50 uncached calls per answer), #124 (no eval `verify` stage), #125 (thresholds not in any identity).

## Options considered

**A. How a run opts into answering**
- **A1. Optional `answer` config block.** No migration, enters `config_hash`. But the config describes the pipeline for chat too, and chat always answers: the block would mean "answer" for runs and nothing for chat, a key one consumer ignores (what ADR-0039 §4 rejects).
- **A2. Run mode, `runs.mode IN ('retrieval','answer')`.** The config body already carries the generation parameters (`model`, `temperature`, `max_output_tokens` are in `DEFAULTS`/flat keys), so a config always describes the full answering pipeline and the run chooses how far to execute it. Costs one migration and one more resume check.

**B. Where verifier identity lives**
- **B1. Env settings (today).** Unrecorded identity (#125); two runs with the same hash can differ in verdicts.
- **B2. Optional `verify` config block** (kind, LLM model, thresholds) in `config_hash`, with the pinned NLI model/revision recorded in the trace (same pattern as `rerank`, ADR-0038 §5).

**C. What the eval trace stores**
- **C1. Counts only** (`claims`, per-verdict totals). Small, but EVAL-9 needs per-claim verdicts to compare with hand labels, judges need the answer text, and ADR-010 needs both to recompute metrics without re-running.
- **C2. Answer text and per-sentence verdicts in the trace.** Larger traces (a few KB per question), fully self-describing.

**D. LLM verifier protocol (#123)**
- **D1. Keep the yes/no-per-pair scorer** behind the NLI verdict logic: ~50 calls per answer, scores are not probabilities, thresholds are meaningless.
- **D2. One JSON call per answer** returning a label and evidence chunk per sentence (ADR-0038 §6 already decided this; this ADR fixes the schema and failure rule).

**E. Variance mode (EVAL-14)**
- **E1. Bypass = no cache read or write.** Variance runs cannot themselves be replayed.
- **E2. Bypass = a distinct cache namespace per repeat** (`<provider ns>|variance:<tag>:<i>`). First execution draws fresh samples; re-running repeat *i* replays it. No special code path in the cache.

## Decision

1. **Run mode (A2).** Migration adds `runs.mode TEXT NOT NULL DEFAULT 'retrieval'`, CHECK `('retrieval','answer')`. Existing runs are `retrieval`. `execute_run` refuses (`RunMismatch`) when the given mode differs from the stored one. An `answer` run requires `model` in the config body. Generator identity is `(model, temperature, max_output_tokens)` in `config_hash`; the provider and its cache namespace go in `runs.environment`.
2. **`verify` optional block (B2), closes #125.** `verify: {kind: "nli"|"llm"|"fake", model: str (llm only, required), supported_threshold: float, misattributed_threshold: float (nli/fake only, default 0.5 each), multilingual?: {kind: "mnli"|"llm"|"fake", model?, thresholds?}}`. Absent means an answer run does not verify (no `verify` stage). Inapplicable keys are rejected, like ADR-0035 retriever keys. Each answer is routed by language (ADR-0041 §6). The top-level verifier is used only when the answer and every context chunk are English. Any Bangla in the answer or the context, including cross-language pairs, uses the `multilingual` sub-block. Without that sub-block the answer gets `error: "unsupported_language"` and `verdicts: null`, never English-NLI verdicts over Bangla text. Chat keeps env-based selection; until chat honours the block, a conversation whose config has a `verify` block is refused with `invalid_pipeline_config` (no silently ignored key). Every verifier exposes an `identity` dict `{verifier, model, revision, thresholds | prompt_version}` used for the trace, whether built from the block or from env.
3. **Shared engine.** Answer runs call `engine.answer_once(origin="eval", history=())` and a new shared `services/verify.py::verify_answer`, which chat's `_verify` also uses. The retrieval-only path is left unchanged in this work (unifying it through the engine is a separate refactor gated by the EVAL-13 test).
4. **Trace shape (C2).** New keys are emitted only when set, so chat traces and existing hashes are unchanged (ADR-0028 §2):
   - `generate`: adds `prompt_hash` and `text` (the raw answer, markers included).
   - `verify`: `{verifier, model, revision, language, context_languages, ms, claims, thresholds?, prompt_version?, error, verdicts}`; `verdicts` is a list of `{sentence_idx, verdict, chunk_id, start, end, score?}` (`score` for `nli`/`fake` only) or `null` when `error` is set.
   - `cache_hit` and cost stay in `llm_calls` (stage `generate` / `verify`), never in the trace. So `det_hash` (unchanged projection: drops `ms`, `*_ms`, `*_at`) covers answer text and verdicts, and a cache replay yields an equal `det_hash` per question. That equality is the EVAL-14 reproducibility test.
5. **LLM verifier (D2), closes #123.** Uncited sentences are decided structurally and never sent; zero remaining sentences means no call. One call per answer, temperature 0, fixed seed, through `CachedLLMClient`, logged as `llm_calls.stage='verify'`. The request carries `response_format: {type: "json_schema", ...}`, so the local runtime constrains decoding to the schema (ADR-0041 §2). `LLMClient.complete` gains an optional `response_format`; the cache key includes it only when set, so existing keys stay valid. Constrained decoding guarantees the syntax, not the meaning, so the semantic validation below still applies. Prompt: rubric, context as `[c1]..[cN]` blocks, numbered sentences each with its resolved cites. Response: `{"verdicts":[{"id":int,"label":"supported"|"misattributed"|"unsupported","evidence":"cN"|null}]}`. Strict validation: ids cover the sent set exactly once; `supported` evidence is one of the sentence's cites; `misattributed` evidence is a context chunk it does not cite; `unsupported` has `null`. Any violation fails the whole answer (`error: "parse_error"`, `verdicts: null`); no partial salvage, no retry (a retry would replay the cached bad response). `VERIFY_PROMPT_VERSION` is recorded and must be bumped with any prompt change (a test pins the prompt hash).
6. **Failure semantics in eval.** Retrieval error, generation `LLMError` after retries, verifier timeout or unavailability: the item is `failed` (retry is cheap, completed LLM calls replay from cache). Retryable `LLMError`s get 2 retries with backoff (2 s, 8 s). A `parse_error`, an `unsupported_language` or a `finish_reason="length"` is a valid, deterministic outcome: the item is `done` with it recorded. Five consecutive failed items stop the loop and leave the run `incomplete`. The eval verify timeout is its own setting (`eval_verify_timeout_s`, default 120 s), not chat's 10 s, so a slow CPU does not change results.
7. **Call cap (user decision: 200).** Models are local and free (ADR-0041), so the cap bounds wall time, not money: measured on the dev box, one uncached generation costs about 1 min (ADR-0041), so 200 calls is about 3-3.5 h. Before executing, the runner computes `pending x calls_per_item` (1 generate, +1 when the top-level or the `multilingual` verifier is `llm`; routing happens after generation, so this is an upper bound) and refuses if it exceeds `--max-llm-calls` (default 200). At run time it counts cache misses and stops (run `incomplete`) at the cap. Replays cost nothing and do not count. `cost_usd` stays NULL for local calls.
8. **Variance mode (E2).** `run --variance-tag T --repeats N --sample K --sample-seed S` creates N `answer` runs over a seeded sample of K questions of the split (`start_run(question_ids=...)`), each with cache namespace suffix `variance:T:i` recorded in `runs.environment` and checked on resume.
9. **Judges are metrics, not pipeline stages (ADR-010).** They run after a run over stored traces, through the cache, write `llm_calls.stage='judge'` and `metric_values` rows whose `params` carry `{judge_model, rubric_version}`. They do not enter `config_hash`; changing the judge produces new metric rows next to the old ones. A judge refuses to score a run whose generator is from the same model family (EVAL-7; family table in ADR-0041).
10. **Abstention (ANS-2, EVAL-10; user decision 2026-12-14).** An answer abstains only when its whole normalised text (markers stripped, case-folded, whitespace collapsed, surrounding quotes and final punctuation trimmed) equals a fixed abstain phrase. Answers that contain the phrase plus anything else count as answered. There is one fixed output phrase per answer language: `ABSTAIN_PHRASES = {"en": "I could not find this in your documents.", "bn": "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।"}` (standard Bangla, user decision 2026-12-15). The answer language is the question's language, so an English question over Bangla documents abstains in English. `is_abstention` checks the system's own output against any phrase in the table. Dialect and colloquial variety is an input concern: golden set B tags each question `register: standard|colloquial|dialect`, and metrics are reported per register.
11. **Cross-language reporting (golden set B).** Each question records `language` (the query language) and `register`. The document language is derived from the evidence spans' text with the same script rule. Retrieval metrics are reported per query-language x document-language cell (en-en, en-bn, bn-en, bn-bn) and per register; abstention P/R and verdict metrics per question language and register. Every cell reports its n (EVAL-11/12: small cells are "no detectable difference" unless the interval excludes zero).

## Consequences (trade-offs accepted)

- Answer runs and retrieval runs with the same config share `config_hash` and are told apart by `runs.mode`. Run lists and compare must show the mode, and compare must refuse answer metrics when one side is a retrieval run.
- Traces grow by the answer text and verdict list (a few KB per question; 60 questions is trivial).
- `det_hash` now covers stochastic outputs. It is equal across cache replays but not across fresh generations. That is the intended EVAL-14 behaviour, and the EVAL-13 gate keeps testing retrieval-only configs.
- Strict all-or-nothing LLM-verifier parsing may produce `parse_error` answers. Their rate is reported as a metric; a high rate is a prompt problem, not something to hide.
- The `Verifier` port changes its return type (verdicts plus an optional LLM-call record), which touches chat.
- Retrieval logic stays duplicated between `runs._answer` and the engine until the follow-up refactor.

## Revisit if

- Chat needs per-conversation verifier selection: chat then honours the `verify` block and the 422 guard goes.
- The LLM verifier's `parse_error` rate exceeds about 5% on golden set A even with schema-constrained decoding: consider a repair turn with its own cache key, or a larger verifier model.
- Runs exceed a few hundred questions or the wall time becomes a problem: consider bounded concurrency (it costs ordering guarantees in logs, not in results).
- A judge needs retrieval-time context that the trace does not store.
