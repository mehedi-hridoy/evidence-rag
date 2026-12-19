# Golden set B: Bangladesh, English and Bangla (`v1.jsonl`)

Frozen golden set for corpus B (`corpus/bangladesh-wiki`, see `docs/corpus/bangladesh-wiki.md`). Issue #163 (ING-7 part 1).

## Provenance

**Agent-curated.** The user delegated curation to the agents on 2026-12-19 (the user waived the hand-curation step used for set A). Every record has `drafted_by: "agent"` and `edited: false`; no human has read, rewritten or verified the questions or answers. The drafting model is `claude-sonnet-5-5`. Treat v1 as a working baseline, not a human-validated benchmark: a human review pass is still open, and the first thing to review is the dialect items below.

**Dialect items need native-speaker review.** The four `register: "dialect"` questions (gb-038 Dhakaiya, gb-039 Sylheti, gb-040 Chittagonian, gb-041 Dhakaiya) were written by a model that is not a native speaker of those dialects. The spellings and word choices follow commonly described features, but may be wrong or unnatural. Their evidence and answers are checked, their wording is not. The colloquial items (standard-language speech style) are lower risk but have had no native review either.

## How it was built

1. `drafting/build_candidates.py` holds the question spec. Evidence is never typed: each item names a document and a key phrase, and the evidence is the whole sentence containing it (it must match exactly one sentence), so every quote is verbatim by construction. Output: `drafting/candidates.jsonl` (57 candidates).
2. `drafting/curate.py freeze` is the curation step. It re-checks every quote against the corpus (NFC), checks every unanswerable question's absent terms (an English and a Bangla term each) against the whole corpus with a case-insensitive search, drops ids listed in `DROP` with a reason (gb-037: the answer went beyond its evidence), enforces the floors below, strips drafting-only keys, validates with the project loader and writes `v1.jsonl`.
3. Terms that turned out to occur in the corpus were replaced before freezing (the first draft used FIFA, Tokyo, Everest and Osmani airport).

Rebuild: `python3 golden/bangladesh-wiki/drafting/build_candidates.py`, then from `backend/`: `uv run python ../golden/bangladesh-wiki/drafting/curate.py freeze --force` (a new frozen file means a new sha256; bump the version instead if a run already pinned v1).

## Counts (56 questions)

| Dimension | Counts |
|---|---|
| Query language | English 23 (41%), Bangla 33 (59%) |
| Register | standard 47, colloquial 5, dialect 4 (non-standard 9) |
| Type | direct 38, multi_passage 5, condition 3, unanswerable 10 |
| Answerable / unanswerable | 46 / 10 (unanswerable: English 6, Bangla 4) |
| Cross-language | 9 |
| Needs native review | 4 (all dialect) |

Language x register: Bangla standard 25, Bangla colloquial 4, Bangla dialect 4, English standard 22, English colloquial 1.

Cross-language means the question language differs from the language of at least one evidence document: English question over a Bangla source (gb-013, gb-014, gb-015, and gb-016 over both), Bangla question over an English source (gb-018, gb-019, gb-020, gb-036 colloquial, gb-041 dialect). Within the 46 answerable questions, 4 of the 9 are English-over-Bangla and 5 are Bangla-over-English.

## Format

Same as set A, plus two fields read by the loader: `language` (`en` or `bn`, the language of the question) and `register` (`standard`, `colloquial`, `dialect`). `doc` is the path under `corpus/bangladesh-wiki/` (for example `bn/padma-river.md`). Unanswerable records have `type: "unanswerable"`, `answerable: false`, empty `evidence` and an empty `reference_answer`; the expected system behaviour is the fixed Bangla abstain phrase "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।" as the whole answer.

## Known limits

- Most questions are single-fact `direct` questions; there are few `multi_passage` and `condition` items (8 together).
- Evidence is one whole sentence, so a retrieved passage that contains the fact but not that exact sentence counts as a partial match under span resolution.
- Reference answers were written by the same model that picked the evidence.
- Unanswerable questions are mostly off-topic by design (the absence is certain); only gb-046 and gb-047 (Padma Bridge length and builder) are near the corpus topics.
