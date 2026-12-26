# ADR-0073: A Citation the Model Forgot

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Extends: ADR-0032 §5 (citations come from the markers the model writes)

## Context

On the live demo the model answered "The lighthouse keeper was called Wrenfield." twice, word for word from the file,
without a citation. The reader got no source, and the sentence check flagged a correct answer.

## Options considered

- **Ask the model again.** Costs a request and time.
- **A stricter prompt.** The rule is already in it; small models still forget.
- **Find the passage in code.** Chosen.

## Decision

In chat, when the last sentence of a finished answer has no citation, has at least 3 content words, and stands word for
word in a passage that was read (letter case, punctuation and line breaks aside), the first such passage is cited. An
answer that ends with a line break or a table row is left as it is. The marker is
sent as a last piece of text. The sentence check then judges it like any other citation.

## Consequences (trade-offs accepted)

- Only the last sentence: text that was already sent is never changed. An uncited sentence before it stays flagged.
- Only wording from the file is covered, not a paraphrase.
- The same words can be part of a longer sentence with another meaning ("It is false that ..."). The sentence check is
  the guard, and it is not perfect.
- The trace does not say that code added the marker.
- Evaluation runs are not changed, so they still measure what the model does.
