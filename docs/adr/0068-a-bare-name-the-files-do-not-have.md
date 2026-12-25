# ADR-0068: The Router Is Told When a Message Is Only a Name

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Extends: ADR-0065 (general answers), ADR-0060 (overviews)

## Context

"sheikh hasina" says nothing about whether the files are meant. The local model routed it to a general answer; Gemini routes it to the files, as the prompt asks when unsure, and the reply was a refusal (#253).

## Options considered

- **Turn the refusal of a short message into a general answer.** Built and rejected in review: no word list tells "photosynthesis" from "pets allowed" in every language, so real questions lost their refusal.
- **Tell the router.** The model that already decides gets one more hint. Chosen.

## Decision

1. When the message, and the query made from it, look like only a name or topic (1 to 4 words, no question or request word, no number, no question mark, not Latin-letter Bangla), the routing prompt gets a hint: general for a well-known name or subject that has nothing to do with the titles, the files for anything that could be a detail in them.
2. The word list only adds the hint. It never decides. Every other rule of ADR-0065 stays: a good match is not routed, a word of the files outweighs the router, `EVIDENCERAG_GENERAL_BELOW=0` turns routing off, and when the router says files a refusal stands.
3. "Collection" means all its files in a request for an overview, and a length such as "in 1 line" does not stop it from being one.

## Consequences (trade-offs accepted)

- Measured on 6 names and 12 topics that belong to the files, with 3 file titles: Gemini 3.5 Flash-Lite 18 of 18, the local Qwen3.5 4B 17 of 18. The miss was "dog policy", which then gets a general answer, with its label and the offer to search the files: at once if a word of it is missing from the files, otherwise after they were searched and did not answer.
- The word list lets some short questions through ("pets allowed", "vara koto"). They get the hint, and the model decides.
- "Tell me about the collection" gives an overview of all files even when one of them is about, say, a stamp collection.
