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

A heading inside a window ruins the score, and one neighbouring sentence is enough to push a correct claim under the 0.9 floor.

## Options considered

- Skip headings only: fixed one live answer and broke two others.
- Skip headings and lower the floor to 0.75: one more wrong claim passed on the held-out set.
- Skip headings and also score the likeliest single sentences at the same 0.9 floor. Chosen.

## Decision

1. A Markdown heading line (up to 3 spaces, 1 to 6 `#`, then whitespace or the end of the line) ends the current window and is in no window.
2. Per claim, the 2 single sentences that share most words with it are scored first, then the windows, then the whole chunks. Sentences and windows count only from 0.9 up. Window size, stride, caps and early stop are unchanged.
3. Ranking reads digits of every script as ASCII, because a number is often all that a Bangla claim shares with an English source.
4. `window_version` becomes 2. A run started with version 1 cannot be resumed.

## Measurement

Hand-written claims, each correct one with an altered twin. Set 1 (short made-up documents) was used to find the problem and choose options. The held-out set (real passages from `corpus/bangladesh-wiki`, with harder altered claims that reuse other facts of the same passage) was written before the options were compared on it, and decided between the last two. **Both are small and written by an agent**; #145 (hand-labelled claims) is still the real check.

| Set | Model | Pairs | Headings skipped only | Floor 0.75 | Chosen |
|---|---|---|---|---|---|
| 1 | English nli | 16 | 2 false, 0 missed | 1, 0 | 1, 0 |
| 1 | mnli | 12 | 2, 0 | 0, 0 | 1, 0 |
| Held-out | English nli | 16 | 5, 3 | 4, 4 | 2, 3 |
| Held-out | mnli | 12 | 4, 1 | 4, 1 | 3, 1 |

"False" is a correct claim flagged. "Missed" is an altered claim passed.

## Consequences (trade-offs accepted)

- About 20 to 30% more model calls than skipping headings alone.
- A claim whose subject is named only in the heading relies on the whole-chunk score.
- A `# comment` line in a code block looks like a heading and is left out of sentences and windows. The whole chunk still holds it.
- Only Markdown headings are recognised, not headings in PDF and TXT files.

## Known limits

- **The check is a hint, not proof.** On the held-out set it passed 3 of 16 altered English claims, for example "The Sundarbans covers 6,017 square kilometres" (the area in Bangladesh, not the total), and flagged 2 of 16 correct ones.
- Rounded or approximate numbers ("about 196,000") are often flagged.

## Revisit if

- #145's labelled set disagrees with these numbers, or verification often times out.
