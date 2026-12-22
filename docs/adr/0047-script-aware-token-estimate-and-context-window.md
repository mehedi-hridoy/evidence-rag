# ADR-0047: Script-Aware Token Estimate and the Context-Window Check

- **Status:** Accepted (tech-lead, 2026-12-23)
- **Date:** 2026-12-23
- **Supersedes:** ADR-0032 §4, in part: the estimate `count = approx_tokens = ceil(len / 4)`, and the consequence that the provider's limit is far above the caps. The rest of §4 (whole turns, newest first, markers stripped) stands.

## Context

ADR-0032 §4 counts history as `ceil(len / 4)`. That fits English, but the pinned generator (ADR-0041) spends about twice as many tokens per character on Bangla (#189: en 0.2457, bn 0.4904 over whole text). A Bangla history therefore takes about 2x its cap, and a maximum-length Bangla question with full history can exceed `num_ctx = 8192`. The runtime truncates an over-long prompt silently (ADR-0041), so evidence can be lost without any error (#196).

## Options considered

- **Keep `ceil(len / 4)` and lower the caps.** No new code, but it shortens English history for a Bangla problem and still checks nothing against the window.
- **The real generator tokenizer.** Exact, but a new dependency and a model file in the API process, tied to one provider.
- **A script-aware character estimate plus a check of the whole prompt.** Deterministic and free, approximate.

## Decision

1. **Estimate.** `approx_tokens` counts characters in the Bengali block (U+0980-U+09FF) at 0.51 tokens and all others at 0.25, rounded up. Text without Bengali counts as before. 0.51 is a compromise: the fit over the 20 corpus B articles is 0.54, but that puts one of the five test samples 18.9% off; 0.51 is 5.0% low on the corpus and keeps all samples within 15%.
2. **Window check.** The whole rendered prompt (system prompt, history, evidence, question) must be estimated at no more than `num_ctx - reserve`. `num_ctx` is `EVIDENCERAG_LLM_NUM_CTX` (default 8192, over 1024).
3. **Reserve.** `reserve = max(1024, config.max_output_tokens)`.
4. **Trim order.** The oldest history turns are dropped first, and are recorded in the context stage like turns dropped by the history cap. Evidence is never trimmed, so the chat context stays equal to `H_B` (ADR-0032).
5. **Overflow is an error.** If the prompt does not fit with no history, the engine raises before the answer call. Chat reports the non-retryable code `context_overflow`; an evaluation item fails with the message.

## Consequences (trade-offs accepted)

- The estimate can still be low, on real Bangla by about 5% on average and more on some passages. The reserve's slack above the default 600 output tokens absorbs part of it.
- A request that used to be sent, and possibly truncated, now fails. A remote model with a larger window needs `EVIDENCERAG_LLM_NUM_CTX` raised.
- The query-rewrite call is not checked. It clips each turn to 500 characters.
- Bangla history that fits the cap is now about half as many characters as before.

## Revisit if

- A provider tokenizer becomes cheaply available, or the generator changes.
- A third script enters the corpora.
