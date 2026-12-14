# ADR-0038: Pinned Local Models for the Reranker and the Claim Verifier

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

RET-4 adds an optional cross-encoder reranker over the top N. ANS-4 adds a verifier interface with a local NLI model as the default and an LLM as the alternative, with four verdicts: supported, misattributed, unsupported, uncited. ADR-008 (PRD §12) fixes sentence-level claims with required citations and accepts NLI's 512-token premise limit. ANS-5 runs verification after the stream and sends it as the final event; v1 flags and never removes. EVAL-13 lists reranking as a deterministic stage that must reproduce bit-for-bit; EVAL-14 sends the LLM verifier through the response cache. ADR-0026 pinned e5 by revision, forced one torch thread and batch size 1, and put the model behind the optional `model` extra with a fake in tests. ADR-0030 deferred two verifier questions here: where `uncited` sentences are stored, and whether the chat trace gets a `verify` stage. The API runs on a small CPU-only VM.

Note: the user waived the core-logic rule (PRD §3 rule 3) on 2026-12-12 for launch speed, so agents write this code. Before launch the user must still be able to explain these modules (PRD §3 rule 7).

## Options considered

- **Reranker:** (a) `bge-reranker-base` (PRD §11): multilingual, about 280M parameters, seconds per query on one CPU thread; (b) `ms-marco-MiniLM-L6-v2`: 6 layers, about 22M parameters, English-only, the standard small baseline; (c) none: RET-4 stays off.
- **Verifier:** (a) a larger NLI model (`nli-deberta-v3-base` or `-large`): better accuracy, 3-10x the CPU cost per pair; (b) `nli-deberta-v3-xsmall`: small, 3 NLI labels, same family; (c) LLM-only: no local model, but cost and latency per answer, and it is stochastic (needs the cache); (d) no verification: ANS-4/5 dropped, the product's main claim unmet.

## Decision

1. **Reranker model:** `cross-encoder/ms-marco-MiniLM-L6-v2` at revision `233902d25c440f23af6f7d6e94d2946bac0bee0a` (HEAD on 2026-12-12). The repo was renamed from `ms-marco-MiniLM-L-6-v2`; use the new ID, not the redirect. The PyTorch weights date from the 2025-04 CrossEncoder export; later commits change only the README. One output logit; the adapter returns the raw logit (`activation_fn=Identity`, never the library's default sigmoid), so trace scores are logits as in PRD §6.
2. **Verifier model:** `cross-encoder/nli-deberta-v3-xsmall` at revision `a150876415327c80daeff35ca6f68f5ed8cf5c24` (HEAD on 2026-12-12; the later commits only add ONNX exports). Labels from the pinned `config.json`: `0 contradiction, 1 entailment, 2 neutral`; the adapter reads `id2label` and asserts this mapping at load. Input order is (premise = chunk text, hypothesis = claim sentence). The tokenizer loads from the pinned `tokenizer.json`, so no `sentencepiece` dependency; a `model` test proves it.
3. **Loading, the same way as ADR-0026:** the reranker ID is `RERANKER_MODEL` in `domain/pipeline.py`, re-exported with `REVISION` as `MODEL_ID`/`REVISION` in `adapters/rerankers/cross_encoder.py`; the verifier pins are `NLI_MODEL_ID`/`NLI_REVISION` in `adapters/verifiers/entailment.py`. `CrossEncoder(MODEL_ID, revision=REVISION, device="cpu")`, loaded lazily on first use behind a lock, one instance per process. Same determinism rules as ADR-0026 decision 5 (the process-wide one-thread setting, `eval()`, `inference_mode()`, float32, **batch size 1**, so no padding). Inference is serialised by a `threading.Lock` per model (fast tokenizers raise "Already borrowed" under concurrent use) and runs through `asyncio.to_thread` (PRD §11). Both come with the optional `model` extra. `snapshot_download` uses the ADR-0026 allow-list (config, tokenizer, `model.safetensors`), never ONNX or `.bin`. The prod image downloads both at build time when `WITH_MODEL=true` and runs with `HF_HUB_OFFLINE=1`.
4. **Truncation:** max length 512. Reranker: (query, passage), truncate the passage only. Verifier: truncate the premise only. The stage output records how many pairs were truncated.
5. **Selection:** settings `EVIDENCERAG_RERANKER = "cross_encoder" | "fake"` (default `cross_encoder`; the model loads only when a config enables `rerank`) and `EVIDENCERAG_VERIFIER = "nli" | "llm" | "fake"`, unset by default, which follows `EVIDENCERAG_EMBEDDER` (`nli` with `e5`, `fake` otherwise). Whether to rerank is an experiment axis, so it goes into the pipeline config as an optional block (ADR-0039): `rerank: {enabled, top_n}` (`top_n` int >= 1, default 20). The block is absent unless given, and absent means no reranking, so existing config hashes keep their meaning. The model is not a config choice: it is the pinned constant above. The `reranked {hits, ms, model, revision, truncated}` stage records the identity, so a run is self-describing. Context selection reads the reranked order when it exists.
6. **Verdicts (per sentence, ADR-008).** `split_sentences` gives the sentences. The fixed abstain phrase (ANS-2) gets no verdict. A sentence's valid citations are its markers that resolve to a context chunk (ADR-0030 rule 5).
   - `uncited`: no valid citation. Decided structurally by the claim logic; no model call.
   - `supported`: at least one cited chunk entails the sentence.
   - `misattributed`: no cited chunk entails it, but another chunk in the generation's context does.
   - `unsupported`: no chunk in the context entails it.
   - NLI "entails" means softmax `p(entailment) >= 0.5` (a constant `ENTAIL_THRESHOLD`, part of the verifier version `nli-v1`; tuning it against EVAL-9 bumps the version). Several cited chunks are checked one by one, stopping at the first entailment. The misattribution check runs only for sentences with no supported citation, over the remaining context chunks, also stopping at the first entailment.
   - The LLM verifier returns the same verdicts for the cited sentences in one call per answer (JSON, temperature 0, through `LLMClient` and its response cache, EVAL-14, `llm_calls.stage = 'verify'`).
7. **Storage (closes the two ADR-0030 deferrals).** Verification runs once the answer has streamed, while the generation is in phase `finishing` (set when the engine yields its final answer, so Stop is a no-op, ADR-0031 decision 6), and **before** the terminal transaction. That transaction then inserts the citations with their verdicts, plus one sentinel row per `uncited` sentence (`marker = ''`, `chunk_id NULL`, `verdict 'uncited'`), so a terminal generation is never updated again (ADR-0030 rule 2 holds without exception). After the commit, `message.completed` and then `verification.completed` are emitted (event order unchanged), and the generation leaves the registry. Trade-off accepted: `message.completed` arrives later by the verification time. For chat, the `citations` table is the record; the trace stays immutable (ADR-0028). An evaluation run verifies before it writes its trace, so eval traces carry `verify {claims, ms, verifier, model, revision}`. If the verifier fails or exceeds `EVIDENCERAG_VERIFIER_TIMEOUT_S`, verdicts stay NULL, `verification.completed` carries `"error": "verifier_unavailable"`, and the answer is committed as `completed` anyway. Keep the timeout (default 10 s) no longer than about twice `generation_shutdown_grace_s`: a redeploy during verification otherwise turns a finished answer into `failed`/`interrupted`. (This replaces an earlier draft that verified after the commit; it was revised in review of #115 before this ADR merged.)
8. **Tests:** `FakeReranker` (score = a hash of (query, passage), deterministic) and `FakeVerifier` (entails when the premise contains the hypothesis, case-folded) in unit tests. Real models only in tests marked `model`, offline, with the CI `HF_HOME` cache keyed by model ID plus revision.

**CPU latency budget (estimates, not measurements).** Assumes one torch thread (ADR-0026), 256-token chunks, a 2,000-token context (about 8 chunks) and an answer of about 6 cited sentences. MiniLM-L6 at about 300 tokens per pair: roughly 40-120 ms per pair, so `rerank_top_n = 20` adds roughly 1-2.5 s, **before the first token**. deberta-v3-xsmall (12 layers, hidden size 384): roughly 100-300 ms per pair. A typical answer needs about 6-12 pairs, so roughly 1-3 s after the stream ends; a misattribution sweep over unsupported sentences can add several seconds more. Budget: p95 verification at most 5 s after `message.completed`, measured on the deploy VM before launch.

## Consequences (trade-offs accepted)

- Both models are English-only, while the embedder is multilingual (ADR-0026). Non-English corpora will rerank and verify badly. The launch corpora are English.
- MiniLM-L6 is weaker than `bge-reranker-base` (PRD §11). We accept that for about a tenth of the CPU cost. PRD §11 now points here.
- xsmall NLI misses paraphrased entailment more often than larger NLI models. EVAL-9 (100 hand-labelled claims) measures this; until it is run, verdicts are labelled as indicative in the UI.
- One thread and batch size 1 keep reranking bit-for-bit (EVAL-13) at a latency cost. Two concurrent answers queue on each model's lock.
- The sentinel row (`marker = ''`) for `uncited` is a convention that readers of `citations` must know; the API maps it to "no citations".
- Two more model downloads, about 90 MB and about 280 MB, in the model image.

## Revisit if

- Measured p95 reranking exceeds 2 s or verification exceeds 5 s on the VM: measure more torch threads (a new ADR that supersedes ADR-0026 decision 5) or the ONNX exports both repos ship.
- EVAL-9 shows verifier precision or recall below about 0.7 for any verdict: try `nli-deberta-v3-base`, or the LLM verifier as default.
- A non-English corpus is added: `bge-reranker-v2-m3` and a multilingual NLI model.
- The verifier-validation set shows compound sentences cause most errors (ADR-008's own trigger).
