# ADR-0055: Claim Windows Stop at Markdown Headings and Leave Them Out

- Status: Accepted (2026-12-25)
- Date: 2026-12-25
- Partially supersedes: ADR-0052 decision 1 (headings were ordinary window sentences) and `window_version` 1. The rest of ADR-0052 stands.

## Context

After ADR-0052 a live answer that repeated its source almost word for word was still flagged. The document was a short Markdown policy. Its best window held the two leave sentences followed by the next section's heading, `## Remote work`:

| Premise | Correct claim | Altered claim |
|---|---|---|
| Window with the trailing heading | 0.014 | 0.003 |
| The same window without it | 0.978 | 0.002 |

(English NLI. The multilingual model: 0.152 and 0.989.)

## Options considered

- Leave it: false warnings on most Markdown files with short sections.
- Stop windows at headings, keep the section's own heading at the start of its first window.
- Stop windows at headings and leave heading lines out. Chosen: fewest false warnings.

## Decision

1. A Markdown heading line (up to 3 spaces, 1 to 6 `#`, then whitespace or the end of the line) ends the current window and is in no window.
2. Everything else in ADR-0052 is unchanged: 3 sentences, stride 2, the 0.9 floor, the caps, the search order. The whole chunk, headings included, is still scored.
3. `window_version` becomes 2. A run started with version 1 cannot be resumed.

## Measurement

New hand-written claims over four short documents (three English, one Bangla and English), each correct claim with an altered twin. **Small, written by an agent, and used to choose between the two options above**, so the numbers are optimistic. #145 (hand-labelled claims) is still the real check.

| Model | Pairs | Method | False warnings | Missed errors | Model calls |
|---|---|---|---|---|---|
| English nli | 15 | version 1 | 3 | 0 | 134 |
| English nli | 15 | own heading kept | 2 | 0 | 93 |
| English nli | 15 | headings left out | 1 | 0 | 90 |
| mnli | 11 | version 1 | 2 | 0 | 117 |
| mnli | 11 | own heading kept | 1 | 0 | 75 |
| mnli | 11 | headings left out | 1 | 0 | 75 |

## Consequences (trade-offs accepted)

- About a third fewer model calls on these documents, so the check is also faster.
- A claim whose subject is named only in the heading relies on the whole-chunk score.
- A `# comment` line in a code block looks like a heading and is left out too. The whole chunk still holds it.
- Only Markdown headings are recognised. Headings in PDF and TXT files are plain lines and can still lower a score.

## Known limits

- Still flagged in the set: "New patients should arrive 15 minutes early" (a list item) and one Bangla claim about an English passage.

## Revisit if

- #145's labelled set shows missed errors above version 1.
