# ADR-0045: Multilingual NLI Model for the `mnli` Verifier

- **Status:** Proposed (2026-12-23)
- **Date:** 2026-12-23
- **Relates to:** ADR-0038 (pinned verifier models), ADR-0040 §2, ADR-0041 §6 and §8.

## Context

ADR-0041 §6 routes any Bangla answer or context to a `multilingual` verifier and defers the model to #145. The English NLI (`cross-encoder/nli-deberta-v3-xsmall`) is English-only and must never see Bangla.

## Decision

1. `kind: "mnli"` uses `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` at revision `b5113eb38ab63efdd7f280f8c144ea8b13f978ce`. It is trained on XNLI (15 languages; Bangla is not among them, so quality there relies on transfer) plus multilingual-NLI-26lang translations, uses the same 3-way label scheme, and is the standard mDeBERTa NLI checkpoint.
2. It is loaded like the English NLI (ADR-0038): pinned revision, `activation_fn=Identity`, and `id2label` must contain entailment, neutral and contradiction, or load fails loudly. It is in `model_pins.PINNED_MODELS`, so the image prefetch downloads it.
3. Bangla quality is unmeasured. EVAL-9 (about 50 human-labelled claims, `mnli` vs `llm`) decides which kind the eval configs use; until then they keep `kind: "llm"` (ADR-0041 §6).

## Consequences

- About 1.1 GB extra in the image cache (base model, safetensors only).
- If EVAL-9 shows `mnli` is clearly worse on Bangla, `mnli` stays available for chat only within its timeout, and this ADR is superseded.
