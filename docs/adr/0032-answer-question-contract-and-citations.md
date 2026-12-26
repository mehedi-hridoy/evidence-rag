# ADR-0032: The `answer_question` Contract, Context Labels and Citation Mapping

- **Status:** Accepted; §4 `count = approx_tokens = ceil(len / 4)` and the "provider limit is far above the caps" consequence partially superseded by ADR-0047
- **Date:** 2026-12-12

## Context

PRD §7 says chat and evaluation call the same `answer_question(config, build, question, history)` and get a trace. Chat streams, can be stopped mid-answer, and must still save a partial trace (ADR-0031). Evaluation drains the call without streaming. ANS-1 requires `[c12]`-style markers. To turn those into clickable spans, a marker has to map to a chunk, and the chunk to `(document_id, start_char, end_char)`. Phase 3 uses the naive baseline retrieval (PRD §13). Rewrite (ADR-015), reranking and the verifier arrive in later phases. Context selection must match how `H_B` is measured for EVAL-5/6 (#46/#47: the longest rank-order prefix whose stored `token_count` sum is at most B). Otherwise the evaluation would measure a context that chat never sees.

## Options considered

- **Shape of the call:** (a) a coroutine that returns `(text, trace)` and takes an `on_delta` callback. Cancelling it loses everything the engine knew, unless the callback also leaks retrieval state. (b) An **async generator of typed engine events**, ending with `Answered`. The caller sees each stage as it completes, so it can assemble a partial trace on cancel. Evaluation drains it with a helper. (c) A mutable "trace builder" passed in. That is shared mutable state across a cancel boundary.
- **Marker labels:** chunk UUIDs in the prompt (long, and models mangle them); per-answer ordinals `c1..cK` in context order. The ordinals are short, stable within one trace, and recoverable from `context.chunks`.
- **Token counting for history and question:** the real LLM tokenizer (provider-specific, and a dependency); the e5 tokenizer (a model load in the API process); `ceil(len(text) / 4)`. The last is deterministic and free. It is used only for the history window, not for the chunk budget.

## Decision

1. **Signature** (`services/engine.py`):
   `def answer_question(deps: EngineDeps, *, origin: Origin, config: ChatConfig, build: IndexBuild, question: str, history: Sequence[Turn]) -> AsyncIterator[EngineEvent]`
   Events, in order: `Prepared` (retrieval and context done; carries `vector: VectorStage`, `context: ContextStage`, `chunks: tuple[ContextChunk, ...]`, `prompt_hash`, `model`), zero or more `TextDelta(text)`, then exactly one `Answered(text, finish_reason, usage, generate: GenerateStage)`. Errors raise typed exceptions (`LLMTimeout`, `LLMProviderError`, `EngineError`). Closing the generator (`aclose()`, or cancelling the consuming task) closes the provider stream. `async def answer_once(...) -> EngineResult` drains the generator for evaluation and CLI.
2. **Trace assembly is a pure function** used on every path (complete, cancel, fail): `build_trace(*, origin, build, config, question, prepared: Prepared | None, generate: GenerateStage | None) -> Trace`. The engine never writes to the database. The caller persists (ADR-0030 rule 3).
3. **Retrieval (Phase 3):** embed the question with the **uncached** query embedder (user questions do not enter the shared `embeddings` cache), `search_build(build, query, k=config.retrieval_k)` (#44), and load chunk text as `documents.text[start:end]` in one query. Then `select_within_budget` (the #47 rule, imported, not re-implemented) with `config.budget_tokens` on stored `token_count`. `ContextStage.tokens` is that sum, the same unit as budget fill.
4. **History window:** `core/context.py: window_history(turns, max_turns, max_tokens, count) -> (kept, dropped)`. It takes whole turns, newest first, and returns them in chronological order. `count = approx_tokens = ceil(len / 4)`. History holds user turns plus the shown text of **completed** assistant turns, with `[cN]` markers stripped, because old labels refer to old contexts. Query rewrite is not in Phase 3: retrieval uses the raw question.
5. **Labels and citations:** the prompt labels the context blocks `[c1]..[cK]` in selection (rank) order. `cN` resolves to `context.chunks[N-1]`. `core/claims.py` splits the text into sentences, and markers that follow a sentence's terminal punctuation belong to that sentence. It parses `[c3]`, `[c3][c5]` and `[c3, c5]` into `(sentence_idx, sentence_start, sentence_end, marker)`. The span shown to the user is the chunk's `(document_id, start_char, end_char)`, read through `GET /documents/{id}/passages`.
6. **Abstention:** the system prompt requires the exact `ABSTAIN_PHRASE = "I could not find this in your documents."` (domain constant) when the context is insufficient. Zero selected chunks short-circuits to that phrase without an LLM call (`finish_reason = "no_context"`).
7. **Trace stages written by chat in Phase 3:** `vector`, `context`, `generate` (`model`, `finish_reason` in `stop|length|no_context|cancelled|error`, `output_chars`, `first_token_ms | null`, `total_ms`). `generate` is a new optional stage, so this is no schema bump (ADR-0028 §2).
8. **Default LLM is the fake** (PLT-1 `FakeLLMClient`), selected by `EVIDENCERAG_LLM_PROVIDER=fake`, so the whole slice runs without an API key. It is deterministic: for each of the first two `[cN]` blocks in the prompt, it emits that block's first sentence (at most 25 words) followed by ` [cN].`, word by word, with a configurable per-token delay. With no blocks, it emits the abstain phrase. It supports failure injection after N tokens.

## Consequences (trade-offs accepted)

- One code path for chat and evaluation. Evaluation pays for an async generator it does not need, which costs one small drain helper.
- Chat context equals `H_B`, so Recall@B measures what the chat model actually saw.
- `approx_tokens` can misjudge history length by about 20-30%. It only caps history, and the provider's own limit is far above the caps.
- Ordinal markers break if a model invents `c99`. That citation is stored with `chunk_id NULL` and shown as invalid; it is never silently dropped.
- The query embedder must match the build's `embed_model`/`embed_revision`. A mismatch is refused at send with 409 `index_incompatible`, not discovered mid-stream.

## Revisit if

- Phase 5 adds rewrite and reranking: they become new events before `Prepared`, and new stages.
- A provider tokenizer becomes available cheaply; then replace `approx_tokens`.
