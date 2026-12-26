# ADR-0023: Agent-Drafted, User-Curated Golden Questions

- **Status:** Accepted; rules 1, 2, 6 and 8 superseded by ADR-0043
- **Date:** 2026-12-02

## Context

PRD §13 Week 1 says "Write the first 20 golden questions by hand", and EVAL-2 asks for 60 questions for corpus A: at least 15% unanswerable, at least 20% paraphrased (written without reusing the documents' wording), and the rest split across direct, multi-passage and condition/exception. EVAL-1 stores evidence as quoted text plus the source document (ADR-007). Issues #14 (first 20) and #16 (remaining 40) would cost the user about 4 hours of drafting by hand. An agent can draft faster, but the golden set is the exam every retrieval and answering change is graded on (EVAL-11, EVAL-12), so who writes it matters.

The core risk: questions phrased by an LLM, with evidence chosen by an LLM, flatter LLM retrieval and answering. The questions copy the source's wording, which helps BM25 and embeddings. The agent picks "easy", self-contained passages. In Phase 6, reference answers and questions from the same model family as the generator or the judge make the scores correlate (EVAL-7).

Question taxonomy (PR #22, M3): `type` is one of `direct | multi_passage | condition | unanswerable`. `paraphrased` is a separate flag that any type can have. `answerable` is kept equal to `type != unanswerable`.

## Options considered

- **All by hand (PRD as written):** No model bias, and the user knows every question. It costs about 4 hours of drafting, and coverage tends to follow the parts of the docs the user already knows.
- **Agent drafts, user curates:** The agent proposes candidates with evidence, and the user keeps, rewrites or discards them and writes the hardest kinds themselves. This saves most of the time spent searching for passages, but bias can leak in unless the process controls it.
- **Agent writes all:** The fastest option. Rejected because the model would write its own exam, and nothing would separate the measurement from the system being measured.

## Decision

**The agent drafts and the user curates**, under these rules:

1. **Unanswerable questions are user-only.** The user writes every `unanswerable` question. The agent drafts none.
2. **Paraphrased questions are rewritten blind.** For every question flagged `paraphrased`, the user writes the final text in their own words without looking at the passage wording.
3. **Over-draft, then discard.** The agent drafts about 1.5x the target (about 30 for #14 and about 60 for #16), and the user keeps the target number. The raw candidate file, discards included, is committed.
4. **Stratified drafting.** Candidates are spread across corpus A's sections (top-level doc directories), in proportion to section size with at least one candidate per section, so coverage is not biased towards whatever the agent read first. Each candidate records its source file.
5. **Provenance per question.** Each JSONL record carries `drafted_by: agent | user` and `edited: bool` (true if the user changed the agent's question text or reference answer). Every result can then be split by provenance.
6. **The user verifies every reference answer.** The user checks each reference answer against its evidence and cuts it down to the facts needed, so the answer does not keep the drafting model's phrasing.
7. **Reproducible drafting.** The drafting prompt, the exact model ID, the date and the corpus commit are committed under `golden/<corpus>/drafting/`, next to the raw candidates.
8. **Measured bias check.** Once retrieval exists, the experiment log reports lexical overlap between question and evidence (content-token recall of the question within its evidence) and Hit@B/coverage (EVAL-5), split by `drafted_by` and `edited`, each with its n.

This changes PRD §13 Week 1 to "Curate the first 20 golden questions from agent drafts (ADR-0023)". EVAL-1 to EVAL-4 are unchanged.

## Consequences (trade-offs accepted)

- It saves about 2-3 hours of user time across #14 and #16. Curation still keeps the user responsible for every question, and the user must be able to explain each one at the gate (PRD §3 rule 7).
- Some bias toward the model's choice of passages remains even after curation. It is measured (rules 5 and 8), not eliminated.
- The golden JSONL schema gains `drafted_by` and `edited`, so the `Question` domain type and the loader need these fields before #14's file can be frozen.
- In Phase 6, the judge model and generator family are compared against the drafting model in this ADR's record. A judge from the same family as the drafting model is a known confound, and it is noted next to any judge result.

## Revisit if

- The provenance split shows agent-drafted questions score materially higher than user-written ones on retrieval or answer metrics (a 95% bootstrap interval on the difference excludes zero), or have clearly higher question-evidence overlap. In that case, rewrite or replace the agent-drafted questions and bump the golden-set version (EVAL-4).
- Curation takes as long as writing by hand, so the time saving disappears.
