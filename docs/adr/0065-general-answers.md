# ADR-0065: Messages That Are Not About the Files Get a General Answer

- Status: Accepted (2026-12-25)
- Date: 2026-12-25
- Relates to: ADR-0050 (fixed replies), ADR-0062 (second look)

## Context

In one chat about a hacking book, "can you tell me about sheikh hasina" took 42 s to say "I could not find this in your documents", and "so do i need document" took 33 s to answer from passages about shellcode. The user asked for normal messages to get a normal answer. Until now the app answered only from the files.

Nearly all the time went into reading passages (17 to 35 s to the first word on the laptop CPU) that such a message does not need.

## Options considered

- **Similarity threshold alone.** Unrelated questions scored up to 0.81 and real questions about a book started at 0.82 in English and 0.77 in Bangla: too close, and "so do i need document" scored 0.835.
- **General answer after a refusal.** Safe, but adds to the 40 s wait.
- **Ask the model first, knowing only the file titles.** About 1.3 s. Chosen, with the threshold as a guard.

## Decision

1. Chat only. When the best similarity is below `EVIDENCERAG_GENERAL_BELOW` (0.86 for e5), the model is asked, from the file titles and the message (rewritten, for a follow-up), whether the message is about the files. Anything but a plain "GENERAL", and any failure, means the files are searched as before. So do collections of more than 20 files, whose titles would not all be shown.
2. The model's "GENERAL" is followed at once only if a content word of the message is hardly in the files (in fewer than 1 to 3 passages, depending on their number), or if it is plain arithmetic. Bangla words are compared without their endings. Otherwise the files are searched, and the general answer takes the place of a refusal, without the second look of ADR-0062.
3. A general message is answered from the model's own knowledge, with up to 4 earlier turns and no passages. It has no citations and is not checked.
4. Its `finish_reason` is `general`, also when it is stopped, cut off or fails, and `retrieval.completed` says `general` before the first word. The page shows from the start: "General answer, not from your documents. It can be wrong or out of date."
5. "Search my documents instead", and every regenerated answer, uses the files.
6. General turns are used to rewrite a follow-up but are left out of a prompt with passages, so that the model cannot cite a passage for them.
7. Whole messages about using the app ("do I need a document", "can I upload an Excel file", "why are you so slow") get a fixed reply, like ADR-0050.
8. Without the setting, or with 0, nothing is routed. Evaluation never is.

This narrows PRD ANS-2: a question that is not about the files is no longer refused. One that is about them still is.

## Measurement

Pinned generator (Qwen3.5 4B), file titles and messages written by an agent, the similarity guard not applied:

| Set | Right route | Median time |
|---|---|---|
| Used to write the prompt | 36 of 39 | 1.3 s |
| New messages | 28 of 30 | 1.3 s |

Of the 5 mistakes, 4 sent a question about the files to a general answer ("what is dependency injection" for a web framework's documentation). The similarity guard is there for these: "what is elicitation" scored 0.884 in its book. It was not enough: "who are script kiddies" scored 0.826 in a hacking book and got a general answer in the first live run, hence decision 2. Examples in the prompt made the router worse (32 of 45) and were dropped.

## Consequences (trade-offs accepted)

- **A small model gets general facts wrong.** The pinned 4B named Jinnah as the first president of Bangladesh. Of 6 everyday facts it got 2 wrong; Gemma 4 E4B got none wrong, but it lost the bake-off on documents (ADR-0042) and loading it for one message takes about 15 s. The label is the only protection. A hosted model should do better.
- A question about the files that is taken for a general one gets an answer without sources. The label shows it.
- A question about the files that scores below 0.86 waits about 1.3 s longer.
- The routing call is not counted in the tokens and cost of the answer.
- The word check was set on one 1,493-passage book. It cannot help a Bangla question about English files.
- File titles that say nothing ("scan001.pdf") were not measured.
- 0.86 belongs to e5. Another embedder needs its own value.

## Revisit if

- The generator or the embedder changes, or traces show file questions answered generally.
