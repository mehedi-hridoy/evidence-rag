# ADR-0068: A Bare Name the Files Do Not Have Gets a General Answer

- Status: Proposed
- Date: 2026-12-26
- Extends: ADR-0065 (general answers), ADR-0060 (overviews)

## Context

"sheikh hasina" says nothing about whether the files are meant. The local model routed it to a general answer; Gemini routes it to the files, as the prompt asks when unsure, and the reply was a refusal (#253).

## Decision

1. The files are still searched first. When the model finds no answer in them, the message is only a name or topic (1 to 4 words, no question or request word, no number), and at least one of its words is hardly in the files, the reply is a general answer with its usual label. Otherwise the refusal stands.
2. A question keeps its refusal: "can I keep a dog in the flat?" must never get a guess.
3. "Collection" means all its files in a request for an overview, and a length such as "in 1 line" does not stop it from being one.

## Consequences (trade-offs accepted)

- A bare topic that was meant for the files ("dog policy") gets a general answer if they lack it. The label says so and offers a search of the files.
- Such a message costs one more model call, and skips the second look at the files (ADR-0062).
