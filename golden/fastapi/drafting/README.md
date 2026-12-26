# Corpus A golden candidates (agent-drafted, ADR-0023)

Status: raw candidates. The frozen set is `golden/fastapi/v1.jsonl`, curated by an agent under the user's 2026-12-19 delegation; see `golden/fastapi/README.md` for provenance, counts and rejected items. The "for the user" steps below were done by the agent, and `review.md` is the filled sheet.

| Field | Value |
|---|---|
| Drafted by | agent, model ID `claude-sonnet-5-5` |
| Date | 2026-12-12 |
| Corpus | `corpus/fastapi`, FastAPI docs `0.165.0`, commit `05e6df7e906c3decba377c37548019973f40bf15` (see `docs/corpus/fastapi.md`) |
| Issues | #14 (first batch, 30 candidates) and #16 (rest, 60) |
| Candidates | 90: direct 57, multi_passage 15, condition 18, unanswerable 0 |
| Paraphrased (`needs_user_rewrite: true`) | 24 |

Note: the corpus on disk has 159 files, not 32. `release-notes.md` (742 KB) and `_llm-test.md` were left out of sampling because they are changelog/test pages.

## Drafting prompt followed

Draft about 90 candidates (about 30 for #14, about 60 for #16); the user keeps 60. Draft no `unanswerable` questions (user-only). Types are `direct | multi_passage | condition`; flag about 25% `paraphrased: true` and `needs_user_rewrite: true` (the user rewrites those blind). Stratify across corpus/fastapi top-level sections (top-level files and directories) in proportion to size, at least one per section, recording `source_file`. Evidence is VERBATIM text copied from the file; multi_passage has 2 or more evidence items from different passages. Reference answers are short. Every record has `drafted_by: "agent"` and `edited: false`.

## Per-section counts

Size is bytes of prose (release notes and `_llm-test.md` excluded). `root` means the top-level `*.md` files. Allocation is proportional to size, nudged up for small sections (how-to, reference) and the three stub sections (about, learn, resources: one each, they hold almost no facts).

| Section | Size | Candidates |
|---|---|---|
| tutorial | 325,024 | 34 |
| advanced | 184,787 | 20 |
| root | 129,683 | 14 |
| deployment | 85,039 | 10 |
| how-to | 39,856 | 6 |
| reference | 18,465 | 3 |
| about | 74 | 1 |
| learn | 206 | 1 |
| resources | 83 | 1 |

## Curation steps for the user

1. Read every candidate and keep **60**. Drop weak, trivial or near-duplicate ones; keep the section and type mix roughly intact.
2. For each `paraphrased: true` record, **rewrite the question blind** (do not look at the evidence), then set `edited: true`. Drop `needs_user_rewrite`.
3. Write **at least 9 unanswerable questions yourself** (15% of 60). Use `type: "unanswerable"`, `answerable: false`, empty evidence and no reference answer. The agent drafted none.
4. **Verify each answer** against the source file: the quote is verbatim (`uv run pytest tests/unit/test_golden_drafting_candidates.py` checks this for the candidates), the reference answer follows from it, and the question has one defensible answer.
5. Strip the drafting-only keys (`source_file`, `section`, `issue`, `needs_user_rewrite`) if you like (the loader ignores them), set `edited: true` on anything you changed, and freeze the file as `golden/fastapi/v1.jsonl` (#18).

## Fast path: the curation sheet

`python3 golden/fastapi/drafting/curate.py sheet` writes `review.md` (already generated). Set each `decision:` to `keep` or `drop`, rewrite the paraphrased questions blind in part 1, and write your unanswerable questions in part 4. Then:

```
cd backend && uv run python ../golden/fastapi/drafting/curate.py freeze
```

It writes `golden/fastapi/v1.jsonl`, computes `edited` by comparing against the draft, strips the drafting-only keys, refuses unrewritten paraphrases or fewer than 9 unanswerables, and validates every record with the project loader.
