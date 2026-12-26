# ADR-0062: A Second Look Before Refusing

- **Status:** Accepted (2026-12-25, by the tech-lead agent under the user's standing delegation)
- **Date:** 2026-12-25
- **Relates to:** ADR-0035 (retrieval), ADR-0050 (chat only behaviour), ADR-0053 (context budget)

## Context

On a laptop the model reads about four passages (budget 1000, ADR-0053). For 24 questions about real books, a passage with the answer ranked in the first 4 for 20 questions and in the first 12 for 23 (a rough check, by text match). "Where did the FBI arrest Kevin in 1995" was refused with the answer at rank 7. In the evaluation, 7 of 20 refusals were wrong.

## Options considered

- **Raise the budget for every question:** about 15 s more on every answer, to help a few.
- **Hybrid search for every question:** no detectable difference on corpus B, and lower in the sample; it does not help Bangla questions about English text.
- **Read more only when the model refuses:** costs one more call on those questions only.

## Decision

1. Chat only, plain search only, once per answer. If the whole answer is the refusal phrase, the engine reads the next passages the model has not seen, up to the same budget, and asks again.
2. The next passages come from the meaning ranking and a BM25 ranking, joined with RRF.
3. Text is held back while it can still be the refusal phrase, so a refusal that is replaced is never shown. Other answers stream as before.
4. A second `retrieval.completed` event replaces the first. The trace keeps the second search and context, and counts the tokens and cost of both calls.
5. Chat only: an answer that repeats the same words (8 to 79 characters, at least two different words) five times is stopped and marked `length`.

## Consequences (trade-offs accepted)

- A true "not found" takes about twice as long.
- A second chance to answer is also a second chance to be wrong when the answer is not there.
- Evaluation runs do not use it, so stored results describe the first look only.
- The first look is not in the trace.

## Revisit if

- Refusals are measured to be wrong rarely enough, or answers to unanswerable questions rise.
