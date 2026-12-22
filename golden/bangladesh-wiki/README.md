# Golden set B: Bangladesh, English and Bangla (`v1.jsonl`)

Frozen golden set for corpus B (`corpus/bangladesh-wiki`, see `docs/corpus/bangladesh-wiki.md`). Issue #163 (ING-7 part 1).

## Provenance

**Agent-curated.** The user delegated curation to the agents on 2026-12-19 (the user waived the hand-curation step used for set A). Every record has `drafted_by: "agent"` and `edited: false`; no human has read, rewritten or verified the questions or answers. The drafting model is `claude-sonnet-5-5`. Treat v1 as a working baseline, not a human-validated benchmark: a human review pass is still open, and the first thing to review is the dialect items below.

**Dialect items need native-speaker review.** The four `register: "dialect"` questions (gb-038 Dhakaiya, gb-039 Sylheti, gb-040 Chittagonian, gb-071 Dhakaiya) were written by a model that is not a native speaker of those dialects. The spellings and word choices follow commonly described features, but may be wrong or unnatural. Their evidence and answers are checked, their wording is not. The tech-lead review of PR #173 also could not certify them (gb-040 used "কুন", which is Sylheti or Noakhali usage; it now uses the Chittagonian "হন"; gb-039 now asks about the place, not the people). **The dialect cell is descriptive only: report it with its n and do not gate on it.** The colloquial items (standard-language speech style) are lower risk but have had no native review either.

## How it was built

1. `drafting/build_candidates.py` holds the question spec. Evidence is never typed: each item names a document and a key phrase, and the evidence is the whole sentence containing it (it must match exactly one sentence), so every quote is verbatim by construction. Output: `drafting/candidates.jsonl` (97 candidates).
2. `drafting/curate.py freeze` is the curation step. It re-checks every quote against the corpus (NFC) and every unanswerable question's absent terms, drops ids listed in `DROP` with a reason, enforces the floors below, strips drafting-only keys, validates with the project loader and writes `v1.jsonl`.
3. Rebuild: `python3 golden/bangladesh-wiki/drafting/build_candidates.py`, then from `backend/`: `uv run python ../golden/bangladesh-wiki/drafting/curate.py freeze --force`. The sha256 of `v1.jsonl` is pinned in `backend/tests/unit/test_golden_b.py`; a new frozen file needs a new pin (or a new version if a run already used v1).

v1 was refrozen once after the tech-lead review of PR #173 (nothing had pinned the first freeze). The first freeze had no paraphrases, cross-language items answerable from the question's own language, world-trivia unanswerables and reference answers that went past their quotes. The rejected candidates stay in `candidates.jsonl` and in `DROP` in `curate.py`, each with its reason.

## Checks the freeze script enforces

- Every quote occurs verbatim (NFC) in its corpus file (the test also resolves it through the parser).
- **Cross-language items (ADR-0040 section 11).** An item whose gold evidence is only in the other language's article carries `absent_in_question_lang`: terms (numbers, names) that must NOT occur in the question-language article of the same topic. The freeze fails if one does, so the fact cannot be answered from the question's own language. Floors: at least 6 English questions over a Bangla-only fact and at least 6 Bangla questions over an English-only fact.
- **Unanswerables.** Every one has an English and a Bangla absent term that occurs in no corpus file. A near-miss also names a `topic`: the English and the Bangla article of that topic exist and contain the given topic terms, while the asked-for fact is absent. At least 6 near-miss items. Absence was also checked by grepping the context of the topic in the en and bn articles.
- **Paraphrases (EVAL-2).** At least 20% of the questions, at least 12, and at least 8 of those over same-language evidence, are `paraphrased: true`. Each was reworded from the old question and its answer only, without re-reading the evidence sentence (ADR-0043 section 2). The curator is the model that drafted the items and had already seen every evidence sentence, so blindness is a procedure, not independence: all 19 rewrites are in that position (gb-001, 004, 005, 006, 007, 010, 012, 021, 023, 026, 027, 028, 029, 033, 052, 053, 055, 056, 057). The new items of the refreeze (gb-058 to gb-099) were written fresh, not rewritten, and are `paraphrased: false`. All paraphrases are same-language, so the paraphrase and cross-language strata do not overlap.
- Reference answers may only state what their quotes contain (ADR-0043 section 3b). The review found four that did not (gb-011, 018, 032, 039); gb-011 now quotes the adjacent sentence, gb-032 asks about the area stated in its quote, gb-039 asks about the place, and gb-018 was dropped.

## Counts (83 questions)

| Dimension | Counts |
|---|---|
| Query language | English 42, Bangla 41 |
| Register | standard 75, colloquial 4, dialect 4 (non-standard 8) |
| Type | direct 58, multi_passage 7, condition 6, unanswerable 12 |
| Split (ADR-0024) dev / test | 50 / 33 |
| Split by type, dev | direct 35, multi_passage 4, condition 4, unanswerable 7 |
| Split by type, test | direct 23, multi_passage 3, condition 2, unanswerable 5 |
| Answerable / unanswerable | 71 / 12 (English 8, Bangla 4; 9 near-miss, 3 world trivia) |
| Paraphrased | 19 (23%), all same-language |
| Cross-language (cell = question language - evidence language) | en-bn 8 (7 only-in-bn plus gb-016, which has evidence in both), bn-en 7 (all only-in-en) |
| Needs native review | 4 (all dialect) |

Answerable cells over all of v1: en-en 26, en-bn 8, bn-bn 30, bn-en 7. In the test split: en-en 13, en-bn 2, bn-bn 8, bn-en 5. Register in the test split: English standard 17, Bangla standard 13, Bangla dialect 2, Bangla colloquial 1. The test cells are small: report every cell with its n, and treat the cross-language, register, condition and dialect cells as descriptive only.

Types: the 6 conditions (gb-072 to gb-077) are real conditions or exceptions ("unless dissolved earlier", "must be a member of parliament", "except on 21 February"). gb-007, 011 and 057 were sequence questions and are now `direct`. The 7 multi_passage items need two sentences each (gb-008, 009, 016, 025, 032, 078, 079).

Topics: 25 of the 30 topics have gold evidence (the first freeze used 12). Padma is no longer dominant.

Cross-language items (the fact is only in the other language):
- English question over Bangla: gb-013, 014, 060 (first woman student), 061 (jamdani exports), 062 (Rajshahi poet), 098 (visitor seats in the Sangsad building), 099 (Ramsar date), plus gb-016 over both.
- Bangla question over English: gb-065, 066, 067 (colloquial), 068, 069 (users of the Bangla script, narrowed to the count), 070, 071 (dialect).

**Absence is checked by fact, and was verified by reading.** The freeze script's absence terms are lexical: the value, plus a distinctive attribute term where one exists (`absent_attr_terms`). They cannot see the same attribute stated with another value, so for every remaining cross-language item the question-language article of the same topic was read for the fact itself (topic or attribute, any wording or value). Findings from that read, after review #173: gb-058 (en says 150 km), gb-063 (en says 113 awards), gb-064 (bn says 86%) and gb-059 (en gives a song count) state the same attribute with another value and were dropped; gb-015 was dropped because en/padma-river.md names Rajshahi as the border district (a conflicting answer); gb-069 was narrowed because bn/bengali-alphabet.md gives the world rank, so only the user count is asked. A replacement draft (the 1976 Baul count) was rejected by the value check because the English article has it. Near-attribute distractors that remain, all with a different attribute: gb-013 (en says the Sundarbans is a World Heritage Site but gives no date), gb-099 (en mentions the Ramsar Convention only as a power-plant dispute, not the designation), gb-065 (bn gives the minar as 10 ft high and 6 ft wide; the question asks the base), gb-061 (en says jamdani declined under British rule, with no export year), gb-098 (en gives the 350 MP seats, not visitor seats). These are lexical checks plus one reader, not independent verification.

## Variant groups

Some questions ask the same fact in different wording or register. They share evidence and can sit on both sides of the dev/test split, so scores on them are correlated; the split is by question id (ADR-0024), not by group. Groups that share a quote:

| Group | Questions (split) | Shared evidence |
|---|---|---|
| Sundarbans tigers | gb-010 (test), gb-017 (dev, colloquial) | en/sundarbans.md |
| Kirtinasha | gb-014 (dev, English over Bangla), gb-022 (dev), gb-038 (test, dialect) | bn/padma-river.md |
| Chittagong river | gb-024 (dev), gb-040 (dev, dialect) | bn/chittagong.md |
| Sylhet tea and scenery | gb-025 (dev), gb-039 (dev, dialect), gb-035 (dev, shrine) | bn/sylhet.md |
| Dhaka river bank | gb-026 (dev), gb-034 (dev, colloquial) | bn/dhaka.md |
| Mujib's birth | gb-030 (test), gb-053 (dev) | bn/sheikh-mujibur-rahman.md |

Gb-001 (English) and gb-054 (Bangla) ask the Padma Bridge date over different documents.

## Format

Same as set A, plus two fields read by the loader: `language` (`en` or `bn`, the language of the question) and `register` (`standard`, `colloquial`, `dialect`). `doc` is the path under `corpus/bangladesh-wiki/` (for example `bn/padma-river.md`). Unanswerable records have `type: "unanswerable"`, `answerable: false`, empty `evidence` and an empty `reference_answer`. The expected system behaviour is the abstain phrase in the question's language (ADR-0040 section 10): "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।" for a Bangla question, the English phrase for an English one. `is_abstention` accepts either, so the metrics do not depend on the language.

## Licence

The quotes in `v1.jsonl` are Wikipedia text and are CC BY-SA 4.0, like the corpus files (see `corpus/bangladesh-wiki/LICENSE`). The surrounding questions and answers and the code are MIT.

## Known limits

- Most questions are single-fact `direct` questions; the cell, register and condition results are descriptive (small n).
- Evidence is one whole sentence, so a retrieved passage that contains the fact but not that exact sentence counts as a partial match under span resolution.
- Reference answers were written by the same model that picked the evidence, and the 19 paraphrases were reworded by the drafting model (same-family confound, ADR-0043 section 5).
- Three unanswerables (gb-042, 044, 051) are world trivia and a score threshold alone may catch them; the other nine are near misses on topics that are in the corpus.
- The Bangla article is not a translation of the English one, so some facts differ between them; the golden set avoids items where they conflict.
