# ADR-0055: Claims Are Also Checked Against Single Sentences; Windows Skip Headings

- Status: Accepted (2026-12-25)
- Date: 2026-12-25
- Partially supersedes: ADR-0052 decisions 1 and 3 (what is scored, and in what order) and `window_version` 1. The rest of ADR-0052 stands.

## Context

After ADR-0052, live answers that repeated a short Markdown policy almost word for word were still flagged. Two causes, measured with the pinned models:

| Premise | Model | Correct claim | Altered claim |
|---|---|---|---|
| Two leave sentences and the next section's heading | English nli | 0.014 | 0.003 |
| The same without the heading | English nli | 0.978 | 0.002 |
| Two sentences, claim about the first | English nli | 0.778 | 0.002 |
| That sentence alone | English nli | 0.986 | 0.001 |
| Two English sentences, Bangla claim about the second | mnli | 0.844 | 0.008 |
| That sentence alone | mnli | 0.917 | 0.011 |

In the first pair, the next section's heading at the end of the window ruined the score. In the others, one neighbouring sentence pushed a correct claim under the 0.9 floor.

## Options considered

- Skip headings only: fixed one live answer and broke two others.
- Skip headings and lower the floor to 0.75: one more wrong claim passed on the selection set.
- Skip headings and also score the likeliest single sentences at the same 0.9 floor. Chosen.

## Decision

1. A Markdown heading line (up to 3 spaces, 1 to 6 `#`, then a space, a tab or the end of the line) ends the current window and is in no window, whatever punctuation it holds (`## 2. Leave`).
2. Per claim, the 2 single sentences that share most words with it are scored first (skipping any without a letter, such as a list's "2."), then the windows, then the whole chunks. Sentences and windows count only from 0.9 up. Window size, stride, caps and early stop are unchanged.
3. Ranking reads digits of every script as ASCII, because a number is often all that a Bangla claim shares with an English source.
4. `window_version` becomes 2. A run started with version 1 cannot be resumed.

## Measurement

Hand-written claims, each correct one with an altered twin: `backend/scripts/claim_check/` (`measure.py` reruns this). The tuning set uses short made-up documents and showed the problem. The selection set uses real passages from `corpus/bangladesh-wiki`, with harder altered claims that reuse other facts of the same passage; it decided between the last two options, so it is not held out. **Both sets are small, written by an agent and used to choose the method, so the numbers are optimistic.** #145 (hand-labelled claims) is still the real check.

Each cell is correct claims flagged, altered claims passed.

| Set | Model | Pairs | Version 1 (ADR-0052) | Headings skipped only | Floor 0.75 | Chosen |
|---|---|---|---|---|---|---|
| Tuning | English nli | 16 | 3, 0 | 2, 0 | 1, 0 | 1, 0 |
| Tuning | mnli | 12 | 2, 0 | 2, 0 | 0, 0 | 1, 0 |
| Selection | English nli | 16 | 2, 2 | 5, 3 | 4, 4 | 2, 3 |
| Selection | mnli | 12 | 4, 1 | 4, 1 | 4, 1 | 3, 1 |
| Both | English nli | 32 | 5, 2 | 7, 3 | 5, 4 | 3, 3 |
| Both | mnli | 24 | 6, 1 | 6, 1 | 4, 1 | 4, 1 |

Against version 1 the gain is on short Markdown documents. On the English selection set it flags no fewer correct claims and passes one more altered claim. Model calls over both sets: English 267 to 289, mnli 252 to 253.

## Consequences (trade-offs accepted)

- **One more wrong English claim passes than before, in exchange for fewer false warnings.** Accepted because warnings on near-verbatim answers would teach readers to ignore the check.
- Worst case, a wrong claim costs 4 more model calls (2 sentences for the cited chunks, 2 for the others): up to 14 sentence and window calls plus the whole chunks. `deploy/llm/local.env` allows 5 s for the whole answer, and a timeout discards every verdict. One wrong Bangla claim over three chunks already took longer than that on version 1 (about 9 s in review), so Bangla answers will often be shown unchecked on a CPU.
- A section's own heading is removed too. In review, keeping it at the front raised three correct two-sentence mnli claims (0.62 to 0.94 in one case), so some of those now rely on the whole-chunk score. Measuring that variant is a follow-up.
- A claim whose subject is named only in the heading relies on the whole-chunk score.
- A `# comment` line in a code block looks like a heading and is left out of sentences and windows. The whole chunk still holds it.
- Only `#` headings are recognised: not underlined, bold or quoted headings, and not headings in PDF and TXT files.

## Known limits

- **The check is a hint, not proof.** On the selection set it flagged 2 of 16 correct English claims and passed 3 of 16 altered ones, for example "The Sundarbans covers 6,017 square kilometres" (the area in Bangladesh, not the total). With mnli it flagged 3 of 12 and passed 1 of 12.
- Approximate numbers ("about 196,000") are often flagged.

## Revisit if

- #145's labelled set disagrees with these numbers, or verification often times out.
