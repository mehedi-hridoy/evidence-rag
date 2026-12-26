# ADR-0070: Read as Much as the Topic Needs

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Supersedes in part: ADR-0065 decision 2 (when "GENERAL" is followed at once)
- Relates to: ADR-0034 (BM25), ADR-0062 (second look), ADR-0067 (Gemini)

## Context

Chat ranks passages by meaning and keeps the best that fit 2,000 tokens. A topic may be one word in a long file, or a
whole chapter. The first hardly moves the vector of its passage and is missed; the second comes back in scattered
pieces. On two collections the needed text reached the model for 18-19% of the one-word questions and 13-17% of the
section questions.

ADR-0065 also gave a wrong general answer when one word of a question was missing from the files ("sun", where the file
says "sunlight"), although the other words were there.

## Options considered

- **A larger budget only.** 23-33% and 21-28%. Not enough.
- **BM25 fused with the vectors (RRF).** 68-71% and 26-35%, and worse on ordinary bilingual questions (0.83 against 0.90).
- **An LLM that plans the search or summarises every section in advance** (query decomposition, RAPTOR or GraphRAG
  style). More model calls for each question or upload; the demo has 500 a day.
- **A pure function over the ranking, the rare words and the headings.** No extra model call. Chosen.

## Decision

1. `core/retrieval/scope.py` `choose` fills the budget in this order: the best passage by meaning; up to 3 passages with a
   rare word of the question (the first if it fits, all of them within 25%); the section the question is about, up to 75% of the budget; the ranking by meaning; and
   gaps of at most 2 passages between two chosen ones.
2. The section is the one whose title is in the question, or else one that has at least 3 of the best 20 passages and at
   least half of its own passages among them. In a small file only the best quarter of the passages votes.
3. Chat only, with vector search. Evaluation pipelines do not change. If the choice fails, the ranking is used as before.
4. The trace stores why each passage was read and where it stands. The page shows this under **How this was found**.
5. The demo uses 5,000 tokens. The default stays 2,000, because a local model on a CPU gets slow with more.
6. "GENERAL" is followed at once only if at least half of the content words are nowhere in the files (was: any one, and
   "hardly" was up to 3 passages). A single mention may be what is asked for.
7. English singular and plural count as the same word, here and in section titles.

## Measurement

[Experiment](../experiments/2026-12-26-scope-search.md): one-word questions 100% on both, sections 93% and 96%, ordinary
questions unchanged against the same budget.

## Consequences (trade-offs accepted)

- Without headings the section rule adds almost nothing.
- The outline of the whole collection is read from the database for each question.
- 5,000 tokens use up the free tokens per minute faster, and a wrong section guess can cost up to 75% of the room.
- A heading of one common word ("Security") counts as named when the question holds that word.
- The rules have constants that were tuned on two collections.

## Revisit if

- Real questions often name a topic in other words than its heading.
- Collections grow so large that reading the outline becomes noticeable.
