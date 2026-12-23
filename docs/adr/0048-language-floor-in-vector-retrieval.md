# ADR-0048: Language Floor: Both Languages Appear in Every Four Vector Hits

- **Status:** Accepted (tech-lead, 2026-12-23)
- **Date:** 2026-12-23
- **Supersedes:** nothing. Adds one optional block under ADR-0039 and one optional trace stage under ADR-0028 §2.

## Context

In a collection with English and Bangla documents, vector search fills the top 20 with chunks in the question's language. When the answer exists only in the other language, it is rarely in the context: English questions over Bangla evidence have Recall@2000 0.0833 (n = 6, golden B v1 dev, #207; descriptive, below the ADR-0044 floor). In the same stored vectors, the Bangla evidence is at rank 1 among the Bangla chunks for five of those six questions (#210). So the embedder finds the evidence, but one list sorted by score across both languages hides it.

Constraints: free local models on CPU, deterministic retrieval (EVAL-13), stored config hashes keep their meaning (ADR-0039), and Bangla is a first-class language.

## Options considered

1. **Detect the question's language, search each document language separately, and interleave the lists** (3 own-language, 1 other). This was the sketch in #210. It needs a question-language rule. `text_language` looks at the script, so romanised Bangla ("padma setu kobe chalu hoy") counts as English. If the embedder ranks Bangla chunks first for such a question, forcing 3 of 4 slots to English makes the result worse than today. It can also push down a cross-language hit that already ranks high.
2. **A floor on the ranking.** Keep the score order, and promote a chunk only when a language is missing from a block of consecutive hits. It needs no question language.
3. **Translate the question with the local LLM and search twice.** It adds an LLM call on CPU before every retrieval, and translation errors become retrieval errors.
4. **A larger multilingual embedder.** New ADR-0026, a migration away from `vector(384)`, and full re-embedding, with no evidence that it removes the effect.

## Decision

Option 2.

1. **Rule.** Start from the exact vector ranking. Fill the final ranking position by position with the best unused hit, except at every position that is a multiple of `every`. There, look at the previous `every - 1` positions. If English or Bangla is missing from them, take the best unused hit in a missing language. If none is left, take the best unused hit as usual. Order within a language never changes, and scores stay the cosine scores, so scores in the final ranking are not monotonic.
2. **The question's language is not determined.** The rule reacts to what the ranking lacks. Mixed-script, romanised and `other` questions need no special case: whichever language crowds the list, the other one gets the slot.
3. **Languages.** `documents.language` decides, one label per document (ADR-0040 §11). Only `en` and `bn` have a floor. Hits from `other` or unlabelled documents compete by score, are never promoted, and do not satisfy the floor.
4. **`every` is 4.** The default context of 2,000 tokens holds 7 fixed chunks of 256 tokens. With `every = 4` the second reserved position is 8, so at most one of those 7 slots is changed. With 3 it would be two. So 4 is the smallest value that costs a same-language question at most one context slot, and the smallest value puts the promoted chunk as high as possible. This holds for 256-token chunks at the default budget; smaller chunks fit more hits and can cost two slots.
5. **Config.** Optional block `language_floor: {"enabled": bool, "every": int >= 2}`. An empty block normalizes to `{"enabled": false, "every": 4}`. An absent block means the behaviour before this ADR, so existing hashes keep their meaning. It is not added to `DEFAULTS` or to the chat default body.
6. **Only for `retriever: vector`.** With `bm25` or `hybrid` the block is rejected, enabled or not (ADR-0035: a key that does not apply is an error). Putting a floored list into RRF would not work: BM25 matches almost only in the question's language, so chunks found by both retrievers outrank a chunk found by one. If hybrid needs a floor later, it goes after fusion, with its own measurement. Hybrid has shown no gain on either corpus so far (#203, #207).
7. **Not together with an enabled reranker.** Both enabled in one config is rejected: the reranker sorts everything into one list again and undoes the floor.
8. **Trace.** `vector` keeps its meaning: the exact top `retrieval_k`, the same hits and scores as without the block. A new optional stage `language_floor {hits, languages, ms}` holds the final ranking; `languages[i]` is the document label of `hits[i]`, because the label column can be recomputed later. `Trace.ranked_hits()` returns it when present (after `reranked` and `fused`, before `vector`), so context selection and metrics need no other change. No schema bump, and `metric_version` is unchanged.
9. **Search.** One exact scan ranks chunks per document language with a window function and returns the best `retrieval_k` of each. The first `retrieval_k` rows in score order are exactly today's result. No index and no migration.

## What the evidence is worth

The idea and the 3-to-1 proportion come from looking at golden B dev results. In the check recorded in #210, strict 3:1 interleaving gave Recall@2000 0.8837 against 0.7791 (n = 43). The value 4 now has the reason in point 4, which does not use those numbers, but it was written by someone who had seen them. Therefore:

- **The dev run is an implementation check, not a confirmation.** The rule equals 3:1 interleaving whenever the top hits are all in one language, and those questions, vectors and builds are the same, so a result near 0.88 is expected in advance. A clearly different number means a bug or a wrong assumption, and is investigated first.
- **It can show** that the paired difference on these questions excludes zero, what it costs same-language questions, and that a one-language corpus is unaffected.
- **It cannot show** that the gain generalises, that 4 is the best value, or anything about romanised Bangla, because golden B has no such question. The cross-language items were also chosen so that the question-language article lacks the fact, which favours this method.
- **No other value of `every` is run on dev for this decision.**
- **Confirmation is one run on the test split at a milestone gate** (28 answerable, 7 of them cross-language). It is a small test: with no losses, about four questions must improve for the interval to exclude zero.

## Consequences (trade-offs accepted)

- In a two-language collection, a same-language question can lose one of its first 7 chunks to a chunk in the other language, even when that chunk is irrelevant. The feature is therefore off by default.
- A collection in one language gets exactly the ranking it has today.
- A document with both languages gets one label, so its minority-language sections count as the majority language.
- Relabelling documents (`backfill-language --recompute`) can change later rankings on an existing build. Stored traces keep the labels they used.
- The search does slightly more work: one check with a stored vector took 7 ms against 4 ms for 1,995 chunks.
- The merge is core logic, written by an agent under the user's waiver of 2026-12-12 (PRD §3 rule 3). The user must still be able to explain it (rule 7).

## Revisit if

- The test-split run shows no detectable gain: try option 3, then option 4.
- Romanised Bangla questions are added to a golden set, or users report them failing.
- Default chunk size or token budget changes: point 4 must be recomputed.
- A third document language is added, or hybrid becomes the default retriever.
