# ADR-0045: Multilingual NLI Model for the `mnli` Verifier

- **Status:** Accepted (tech-lead, 2026-12-23)
- **Date:** 2026-12-23
- **Relates to:** ADR-0038 (pinned verifier models), ADR-0040 §2, ADR-0041 §6 and §8.

## Context

ADR-0041 §6 routes any Bangla answer or context to a `multilingual` verifier and defers the model to #145. The English NLI (`cross-encoder/nli-deberta-v3-xsmall`) is English-only and must never see Bangla.

## Decision

1. `kind: "mnli"` uses `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` at revision `b5113eb38ab63efdd7f280f8c144ea8b13f978ce`. It is fine-tuned on XNLI plus multilingual-NLI-26lang-2mil7, which lists `bn` (machine-translated) and adds 10% cross-lingual EN<->X pairs, so Bangla is in its training data and quality does not rely on zero-shot transfer. The licence is MIT. It uses the same 3-way label scheme, and is the standard mDeBERTa NLI checkpoint.
2. It is loaded like the English NLI (ADR-0038): pinned revision, `activation_fn=Identity`, and `id2label` must contain entailment, neutral and contradiction, or load fails loudly. It is in `model_pins.PINNED_MODELS`, so the image prefetch downloads it.
3. No Bangla accuracy is published (the XNLI test set has no `bn`), so Bangla quality is unmeasured here. EVAL-9 (about 50 human-labelled claims, `mnli` vs `llm`) decides which kind the eval configs use; until then they keep `kind: "llm"` (ADR-0041 §6).

## Consequences

- About 575 MB extra in the image cache under our allow-list (`model.safetensors` 557.7 MB + `tokenizer.json` 16.3 MB).
- If EVAL-9 shows `mnli` is clearly worse on Bangla, `mnli` stays available for chat only within its timeout, and this ADR is superseded.
