# ADR-0074: One Mention Counts, and Plurals Match

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Supersedes in part: ADR-0070 decision 6
- Relates to: ADR-0065 (general answers)

## Context

On the live demo "tell me about crocodiles" got a general answer, although a file mentions a "mugger crocodile" once. The
word check compared exact spellings. In long files it also ignored a word with fewer than 2 or 3 mentions.

## Options considered

- **A stemmer (Porter, Snowball).** Also joins words that differ in meaning, and is one more dependency.
- **Compare every spelling a word could be the plural of.** A few lines, no dependency. Chosen.

## Decision

1. English singular and plural match in the rare-word search, in the check before a general answer and in section titles.
   A word found exactly, in at most 3 passages, keeps priority over its other form. BM25 ranking does not change.
2. "GENERAL" is followed at once only if at least half of the content words are in no passage at all.

## Measurement

[Experiment](../experiments/2026-12-26-scope-search.md): one-word questions 100% on both collections (Wikipedia was 94%),
the rest unchanged. Without the priority in decision 1, FastAPI fell to 94%.

## Consequences (trade-offs accepted)

- Irregular plurals ("mice"), verb forms and compounds are not matched.
- Spelling can mislead ("lens" and "len"). Known cases such as "https" are listed in the code.
- A general question that shares a word with the files is searched first, so its general answer takes one more request.
