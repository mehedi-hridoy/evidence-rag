# ADR-0043: Golden Sets Are Agent-Curated Under User Delegation

- **Status:** Accepted (2026-12-19)
- **Date:** 2026-12-19
- **Supersedes:** ADR-0023 rules 1 (unanswerables are user-only), 2 (the user rewrites paraphrases blind), 6 (the user verifies every reference answer) and 8 (the full provenance bias check). Rules 3, 4, 5 and 7 and the taxonomy still stand.

## Context

ADR-0023 made the user the curator: they wrote the unanswerable questions, rewrote paraphrases without seeing the passage, and checked every answer. On 2026-12-19 the user delegated the task to the agents ("from now don't wait for any of my decision. let's agent handle everything"). Golden set A v1 (#18, PR #166) was therefore curated by an agent, `claude-sonnet-5-5`, the same model that drafted the candidates. Waiting for a human review would block every measured gate (#51 onward).

## Decision

1. **Agent curation is allowed, and must be declared.** An agent may write unanswerable questions, rewrite paraphrases and verify answers. Every record then has `drafted_by: agent`, and the golden README states in its first section that the set is agent-curated, with the curator model ID, the date and the delegation.
2. **Blind rewrites** are done from the question and answer only, before reading that item's evidence. The README lists every item whose evidence the curator had already seen. The curator is the drafting model, so blindness is a procedure, not independence.
3. **What replaces rule 6's answer check.** (a) Every quote is verbatim in the corpus file and resolves to exactly one span through `core.evaluation.resolve` (a test, run in CI). (b) A reference answer may only state facts that are in its quotes; quotes are extended verbatim, or the answer is trimmed, when it says more. (c) The review step lists each rejected candidate with a reason. (d) Unanswerables record the grep terms used and near-miss passages.
4. **Rule 8 is reduced.** With every record `agent`, `drafted_by` no longer splits the set. The bias check (question-evidence overlap and Hit@B) is reported split by `edited` only, with each n, and gate reports say the set is agent-curated.
5. **Same-family confound.** Drafting, rewriting, answer generation and the judge may share a model family. Any result that uses a judge or generator from the family of `claude-sonnet-5-5` is flagged next to the number, and a judge from another family is preferred when one is available (free local models only, per the project's constraints).
6. **Cut a v2 after human review.** When a human reviews the set, the reviewed set becomes `v2` with `drafted_by: user` on every record the human wrote or rewrote and `edited: true` on those they changed. `v1` is never edited. Runs record the golden sha256 (pinned by a test), so v1 and v2 results are not mixed. Reports compare v1 and v2 results on the questions they share.
7. **Corpus B follows the same rules**, including a declared curator, hash pinning, a per-type split (ADR-0024) and, for Bangla items, the language and register fields.

## Consequences

- Gates can be measured now. Scores on v1 may be inflated by shared model family and high lexical overlap, and are best read as regression signals, not absolute quality.
- The provenance split of ADR-0023 rule 8 has no power until v2 exists.
- A reader of a gate report cannot assume a human ever read a question; the README and reports must say so.

## Revisit if

- A human reviews the set (cut v2, point 6).
- The `edited` split shows a material difference in retrieval or answer metrics (95% bootstrap interval excludes zero), which would suggest rewriting more questions.
