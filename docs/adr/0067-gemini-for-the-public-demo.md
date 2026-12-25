# ADR-0067: Gemini for the Public Demo

- Status: Accepted (2026-12-26)
- Date: 2026-12-25
- Relates to: ADR-0026 (e5), ADR-0040 and ADR-0041 (claim checks, model runtime), ADR-0066 (backup model)

## Context

The public demo (#250) runs on a free server with 512 MB of memory. e5, the reranker and the claim checkers need torch and do not fit. The user agreed that the demo's text may go to a free outside service, for the demo only. The app on the user's computer keeps its local models.

## Decision

1. `EVIDENCERAG_EMBEDDER=gemini` with `EVIDENCERAG_EMBEDDER_API_KEY` uses `gemini-embedding-2` over HTTP at 384 dimensions, so the database does not change. The default stays `e5`.
2. Texts carry the prefixes documented for this model. A query gets 3 tries of at most 4 s, so it fails after 14 s at worst, with a message that asks to try again. A batch of document passages gets 5 tries of at most 30 s with growing waits, about 4 minutes at worst.
3. Chunks are sized by pieces of at most 4 letters, because no tokenizer file is available there.
4. With this embedder the claim checks default to `llm`, never to the fake, which exists for tests.
5. `EVIDENCERAG_LLM_SEND_SEED=false` leaves `seed` out of requests. Gemini answers 400 to it. The backup model never gets it. The trace and the evaluation cache key then hold no seed.
6. The routing reply may use 16 tokens instead of 4. Gemini 3.5 and 3.1 Flash-Lite return nothing at 4, and the right word at 8. Only the first line of the reply counts.

## Consequences (trade-offs accepted)

- 384 is inside the range the service documents (128 to 3,072) but below the sizes it recommends (768 and up). Search quality is not measured on the golden sets yet.
- Chunks are cut at other places than with e5, so results of the two are not comparable, and a collection must be indexed again after a switch.
- `EVIDENCERAG_GENERAL_BELOW` was set for e5 and must be set again for this model. In a first trial of 13 questions on 4 sample documents, questions the files answer scored 0.61 to 0.80 and general ones 0.55 to 0.65. They overlap, so the routing call decides; 0.75 is a starting value that skips the call for clear matches.
- The service publishes no revision. If Google changes the model, old and new vectors mix without notice.
- In that trial answers were complete, claim check included, in 5 to 10 s with Gemini 3.5 Flash-Lite. The model's first words took 1 to 3 s of that. One later call failed with 503, so the backup (ADR-0066) is needed for more than limits.
- Without a seed, at temperature 0, Regenerate may give the same answer again.
- A stopped or failed answer still records the planned seed, sent or not.
- The claim check took 2 to 4 s. `docker-compose.prod.yml` allows 5 s by default, set for local models; the demo should allow 10 (`EVIDENCERAG_VERIFIER_TIMEOUT_S`), the most ADR-0038 advises.
- An answer costs up to 4 requests to the language model (rewrite, route, answer, claim check) and one to the embedding service.
- On the free tier Google may use the text to improve its products. The demo must say so where people upload.
