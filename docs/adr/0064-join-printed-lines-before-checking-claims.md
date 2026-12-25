# ADR-0064: Join Printed Lines Before Checking Claims

- Status: Accepted (2026-12-25)
- Date: 2026-12-25
- Partially supersedes: `window_version` 2 of ADR-0055. Its decisions stand.

## Context

Correct answers about PDF books were marked "could not be confirmed in the sources", even when they repeated the book almost word for word. A PDF page breaks lines anywhere, and the check took every line break for the end of a sentence. Its "sentences" were fragments such as "but it can also be used to solidify your pretext and gain access to information. All".

Line breaks cannot simply be ignored: in Markdown they separate list items and table rows.

## Decision

1. Before a passage is cut into sentences, a line is joined to the next when it has 40 characters or more, does not end with `.`, `!`, `?`, `।`, `॥`, `:` or `|`, is not a heading, and the next line is not blank, a list item (including the bullets PDFs use, such as `●` or `▪`), a table row, a quote or a heading.
2. A word split by a hyphen is put back together ("engi-" and "neering"). Before a capital the hyphen stays ("Anglo-Saxons").
3. Only the text given to the check changes. Stored passages, citations and offsets do not. The whole-passage score still uses the passage as it is.
4. `window_version` becomes 3. A run started with version 2 cannot be resumed.

## Measurement

`backend/scripts/claim_check/measure.py <model> wrapped` breaks the passages of ADR-0055's claims into 75-character lines. Each cell is correct claims flagged, altered claims passed, over both sets.

| Model | Pairs | Unbroken lines, before and after | Broken lines, before | Broken lines, after |
|---|---|---|---|---|
| English nli | 32 | 3, 3 | 5, 3 | 3, 3 |
| mnli | 24 | 4, 1 | 5, 1 | 4, 1 |

Broken lines now give the same result as unbroken ones, with fewer model calls (English 338 to 289, mnli 278 to 253).

On 68 cited statements from real answers about five English PDF books, 26 are confirmed instead of 17. Paired with the passage of another statement, none is confirmed, before or after. Of 7 altered statements, 1 passed before and none after. The 68 were not labelled: some are wrong or summarise several pages, so 68 is not the target.

## Consequences

- Many correct statements about books are still flagged, mostly ones that reword or combine sentences. The check stays a hint, not proof.
- A title of 40 characters or more without a full stop is joined to the text below it.
- Table rows without `|` and lines of code are joined when they have 40 characters or more.
- A real hyphen at the end of a line is lost: "well-" and "known" become "wellknown".
- Lines shorter than 40 characters (narrow columns) are not joined.
- Extra spaces inside words ("defi ning"), which some PDFs produce, are not repaired.
- A name with an initial ("Phillip L. Wylie") is still cut in two in the answer (#244).

## Revisit if

- #145's labelled claims disagree with these numbers.
