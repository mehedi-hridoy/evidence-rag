# ADR-0052: The Claim Check Scores Passage Windows

- Status: Accepted (2026-12-25; decisions 1 and 3 partially superseded by ADR-0055)
- Date: 2026-12-25
- Relates to: ADR-0038 §6 (partially superseded: no-early-stop rule), ADR-0045, issues #224 and #145.

## Context

Correct answers were flagged. An NLI model gives a low score when the premise (a whole chunk) holds text unrelated to the claim. Issue #224 measured 0.062 for a correct claim against its chunk and 0.945 against the one sentence. The live English example scores 0.479 against its chunk with the English NLI (threshold 0.5). Comma-separated markers (`. [c1], [c3]`) also left stray commas in the claim text.

## Options considered

- Whole chunk only (before): cheap, false warnings.
- Windows with the same threshold as the whole chunk: in the measurement, more missed errors (wrong claims scored 0.5-0.8 on short premises) for window sizes 1, 2, 3 and 5.
- Windows that count only from a higher score, plus the whole chunk. Chosen.
- Larger NLI model or LLM verifier: too slow on the CPU host.

## Decision

1. Each chunk is scored by windows of 3 consecutive sentences, stride 2 (`split_sentences`, so headings, list items, table rows and the danda are boundaries; a "sentence" over 600 characters is cut at whitespace), and as a whole chunk.
2. A window score counts only if it is at least 0.9 (`WINDOW_MIN_SCORE`) and reaches the configured threshold. The whole chunk keeps the configured threshold, so whatever passed before still passes.
3. Order and cost: cited chunks first. Windows are ranked by words shared with the claim; at most 6 (cited) and 4 (other chunks, for `misattributed`) are scored per claim, then the whole chunks. The search stops at the first score that reaches the threshold. The recorded chunk is therefore the first supporting one, not necessarily the best.
4. Pairs are still scored one at a time (batch size 1, ADR-0026/0038 determinism), so early stop costs nothing extra.
5. A claim that needs several distant sentences relies on the whole chunk, as before.
6. The nli, mnli and fake verifier identity and the trace `verify` stage carry `window_version` (1). Old traces have none and still load. A run started before this change cannot be resumed. The `llm` verifier is unchanged.
7. Markers separated by commas or semicolons form one citation run.

## Measurement

Hand-written claims from `corpus/bangladesh-wiki` (English, Bangla and mixed chunks), each correct one with an altered twin. **Small sample, written by an agent, and the 0.9 floor and window size were chosen on this same set**, so these numbers are optimistic. #145 (hand-labelled claims) is the real check. CPU, one torch thread, other work running (load about 4 on 8 cores); times are indicative.

| Model | Pairs (correct + altered) | Method | False warnings | Missed errors | Mean ms per claim |
|---|---|---|---|---|---|
| mnli | 13 + 13 | whole chunk | 2/13 | 1/13 | 1500 |
| mnli | 13 + 13 | 3/2, floor 0.9 | 0/13 | 1/13 | 2500 |
| English nli | 6 + 6 | whole chunk | 6/6 | 0/6 | 380 |
| English nli | 6 + 6 | 3/2, floor 0.9 | 1/6 | 0/6 | 660 |

Without the floor, mnli 3/2 missed 5/13. The one remaining mnli miss also passes on the whole chunk.

## Consequences (trade-offs accepted)

- A wrong claim costs more: up to 10 extra window pairs on top of the whole chunks. Correct claims usually stop after one or two windows. Added time per answer is the number of claims times the per-claim difference above (about 1 s per claim for mnli on average).
- Several wrong claims in one answer can exceed `verifier_timeout_s` (10 s), which yields `verifier_unavailable`. Whole-chunk scoring could already do that with 8 context chunks on this host.
- More premises give more chances of a false "supported"; the floor limits it but does not remove it.
- An old answer with comma-separated markers splits into more sentences than when it was verified. The chat UI uses the stored offsets. The replayed `GET /generations/{id}/events` endpoint keys each stored row to the sentence that contains its `sentence_start`, so verdicts stay on the right text; the newly split sentences carry none.
- A timeout or cancel stops the verification thread at its next model call; the call in progress still finishes.

## Known limits

- 0 false warnings in 13 still allows a true rate of roughly 20%.
- The cap of 6 windows ranks by shared words, which does not help an English claim over Bangla chunks.
- Close paraphrases can still be flagged: the live answer "The Bangladesh Liberation War concluded with the creation of Bangladesh on 16 December 1971" was flagged against a passage that says only "Bangladesh became a sovereign nation on 16 December 1971".

## Revisit if

- #145's labelled set shows missed errors above whole-chunk scoring, or verification often times out.
