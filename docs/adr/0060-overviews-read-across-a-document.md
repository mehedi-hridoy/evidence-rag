# ADR-0060: Overviews Read Across a Document Instead of Searching

- **Status:** Accepted (2026-12-25, under the user's standing delegation)
- **Date:** 2026-12-25
- **Relates to:** ADR-0032 (prompt and context), ADR-0050 (fixed replies), ADR-0053 (context budget)

## Context

"Summarise this pdf" is one of the first things a person asks, and it failed. Search ranks passages by closeness to the question, and no passage is close to "summarise this pdf". The prompt then tells the model to refuse.

## Options considered

- **Let the model decide with a routing call:** handles free wording, but adds a model call of several seconds to every question.
- **Summarise every document when it is added:** instant later, but minutes of CPU per upload for something that may never be asked.
- **Read everything in parts and merge the summaries:** complete, but many minutes for a long document on a laptop.
- **A word list plus evenly spread passages:** no extra model call, a bounded wait, and incomplete on long documents.

## Decision

1. A message is an overview request only if **every word** in it is on a list (English, Bangla and Bangla in Latin letters, with common misspellings of "summarise") and it has a summary phrase. "Summarise the refund policy" is still searched. Chat only; evaluation runs never use it.
2. It is about the file named in the message, else all files if it says "these files", else the newest document.
3. The passages are taken evenly from the first to the last, up to twice the context budget and at most a third of the prompt's room (Bangla takes about twice as many tokens in the language model as in the embedder that counted them). The answer may be twice as long as usual. There is no search, no rewrite and no chat history. The prompt asks for one sentence on what the document is and three to six cited points.
4. If passages were left out, `finish_reason` is `overview_partial`, and the app says that not every page was read.
5. The trace has a `context` stage and no ranking stage. The trace page then says the document was read across.
6. When an answer is not found, or a statement is not confirmed, the app offers the passages the search ranked highest, so the reader can check without the model.

## Consequences (trade-offs accepted)

- Wording outside the list falls back to search and may be refused; the app then offers "Summarise the document".
- An overview takes about twice as long as an answer.
- The quality of overviews has not been measured.

## Revisit if

- People often ask for overviews in words the list does not have, or need complete summaries of long documents.
