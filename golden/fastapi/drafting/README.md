# Golden-set drafting record: corpus A (FastAPI docs)

Raw agent-drafted candidates for issues #14 (first 20) and #16 (remaining 40). Rules: ADR-0023 (agent drafts, user curates). This file is the rule 7 record. The discards stay in `candidates.jsonl` (rule 3).

| Field | Value |
|---|---|
| Drafting model | Anthropic Claude Sonnet 5.5, model ID `claude-sonnet-5-5` (run as the `qa-engineer` agent in Claude Code) |
| Date | 2026-12-02 |
| Corpus | FastAPI docs 0.165.0, commit `05e6df7e906c3decba377c37548019973f40bf15` (see `docs/corpus/fastapi.md`), read from `corpus/fastapi/` |
| Output | `candidates.jsonl`, 97 records |

Because the drafting model is a Claude model, a Claude judge or generator in Phase 6 is a known confound (ADR-0023 Consequences). Note it next to any judge result.

## Drafting instructions followed

The task prompt, condensed:

1. Draft about 90 candidates of types `direct`, `multi_passage` and `condition` only. Do **not** draft `unanswerable` (ADR-0023 rule 1). Target mix about 45% direct, 25% multi_passage, 30% condition.
2. Spread across the top-level sections of the corpus in proportion to size, at least one per section (rule 4). Top-level `.md` files directly under `corpus/fastapi/` form the section `root`. `release-notes.md` (742 KB, contributor and release trivia) was excluded from drafting.
3. Per record: `id`, `question`, `type`, `paraphrased` (false everywhere), `answerable` (true), `reference_answer` (short, only what the evidence supports), `evidence` (list of `{doc, text}`, `text` a VERBATIM substring of the file), `section`, `drafted_by` ("agent"), `edited` (false), `paraphrase_candidate`.
4. `multi_passage` has at least 2 evidence items (may span files). `condition` questions must hinge on an explicit condition or exception in the text.
5. Questions a real FastAPI user would ask. Avoid questions answerable by copying a heading. No contributor or release-note trivia. Quotes are 1-3 sentences, not whole sections.
6. Every quote is machine-checked against its file (see Verification).

Known weaknesses of this draft (the agent chose passages and phrased questions itself, so lexical overlap with the text is high; see ADR-0023 context):

- Questions reuse the docs' vocabulary. This is why `paraphrase_candidate` exists.
- `about`, `learn` and `resources` each contain a single sentence. The one candidate per section (rule 4) is low value. Drop them if you are fine with that, or replace them. They are cand-089 to cand-091.
- The condition share (34%) is above the 30% target and multi_passage (25%) is on target; direct is 41%.

## Counts

Per type:

| type | n | share |
|---|---|---|
| direct | 40 | 41% |
| multi_passage | 24 | 25% |
| condition | 33 | 34% |
| unanswerable | 0 | (user writes these, rule 1) |

Per section (corpus size excludes release notes):

| section | n | notes |
|---|---|---|
| tutorial | 42 | 51 files, 325 KB |
| advanced | 19 | 36 files, 185 KB |
| deployment | 12 | 9 files, 85 KB |
| root | 10 | top-level `.md` files |
| how-to | 7 | 12 files, 40 KB |
| reference | 4 | 24 files, 18 KB |
| about | 1 | 1 file, 74 B |
| learn | 1 | 1 file, 206 B |
| resources | 1 | 1 file, 83 B |

Type by section (direct / multi_passage / condition): tutorial 15/10/17, advanced 7/6/6, deployment 6/4/2, root 6/1/3, how-to 1/2/4, reference 2/1/1, about 1/0/0, learn 1/0/0, resources 1/0/0.

`paraphrase_candidate: true` on 49 records (questions on concepts where the user can rewrite the question in their own words without reusing the passage's phrasing).

## Verification

`verify.py` (kept outside the repo) loads `candidates.jsonl` and checks, for every evidence item, that `text` occurs in `corpus/fastapi/<doc>`. Result: 97 records, 134 quotes, all 134 occur exactly once (0 missing, 0 ambiguous). It also checks unique IDs and questions, allowed types, `answerable == true`, `paraphrased == false`, `drafted_by == "agent"`, `edited == false`, and at least 2 evidence items for every `multi_passage`.

This is an exact-substring check on the raw Markdown. The loader (EVAL-1) resolves against the parsed text, so quotes containing Markdown (links, `**bold**`) may need the whitespace-normalised fallback; D4 is the real test.

## Curation checklist (for the user)

Process for each record: read the question, read the quote in the corpus file, decide keep / rewrite / drop.

- [ ] **#14: keep 20.** Aim for a mix of types and at least 4 paraphrased. Include a spread of sections, not only tutorial.
- [ ] **#16: keep 40 more** (60 total). Final mix per EVAL-2: at least 15% unanswerable (at least 9), at least 20% paraphrased (at least 12), the rest across direct, multi_passage and condition.
- [ ] **Write at least 9 unanswerable questions yourself** (rule 1). Do not ask an agent for them. Make them plausible: on-topic for FastAPI but not stated in the corpus. Check that the corpus really lacks the answer (grep it).
- [ ] **Rewrite at least 12 paraphrased questions blind** (rule 2): do not look at the passage while writing. Start from `paraphrase_candidate: true` records. Then set `paraphrased: true`.
- [ ] **Check and trim every reference answer** against its evidence (rule 6). Cut it to the facts needed, in your own wording. Remove anything the quote does not support.
- [ ] **Set `edited: true`** whenever you change the question text or reference answer (rule 5). Keep `drafted_by: "agent"` on records that started as agent drafts; set `drafted_by: "user"` on your own.
- [ ] Remove near-duplicates, for example the several CORS questions in `tutorial/cors.md`, the two `response_model_exclude_unset` questions, and the overlapping worker/container questions in `deployment/`.
- [ ] Check that each condition question really turns on the condition, and that each multi_passage question truly needs both quotes.
- [ ] Re-check that kept evidence still resolves (D4 / EVAL-1 loader) after any edit to quotes.
- [ ] Be able to explain every kept question at the gate (PRD §3 rule 7).
- [ ] Do not edit `candidates.jsonl` in place. Write the curated set to a separate file (`golden/fastapi/v1.jsonl` when frozen, EVAL-4) so the raw drafts stay as committed.
