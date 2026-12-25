# ADR-0063: Search Again in the Language of the Documents, and Name the Files

- **Status:** Proposed
- **Date:** 2026-12-25
- **Relates to:** ADR-0044 (languages), ADR-0062 (second look)

## Context

Tried with English books:

- A Bangla question ("in which city was Kevin Mitnick arrested?") was refused, also after the second look. The passage that answers it ranked 10th for the Bangla question and 2nd for the English one with word search added. The app promises questions in both languages.
- A question in Bangla typed in Latin letters made the model repeat itself.
- "Which book talks about Python debugging?" got an invented title: the model never sees file names.

## Options considered

- **Translate every question before searching:** finds more, but adds about 10 s to every answer.
- **A larger multilingual embedder:** better ranking, but every document must be indexed again, more slowly.
- **Translate only when the first look fails:** costs time only on those questions.

## Decision

1. Chat only. On the second look, if the question is in another language than the passages found (English or Bangla), the model translates it. Then meaning search and word search run with the translation. The answer is still written for the original question, in its language.
2. A question counts as Latin-letter Bangla if at least two words, and a third of all words, are on a short list. It is answered in Bangla script. No golden question matches the list, so evaluation prompts do not change.
3. If translating fails or takes over 40 s, the second look searches with the original words.
4. When the passages come from several files, each block names its file. Chat only.
5. The trace shows the translation as the rewritten question.

## Consequences (trade-offs accepted)

- A Bangla question about English text can take three model calls.
- The translation call is not counted in the answer's tokens and cost.
- Names can be mistranslated, and then the second look also fails.

## Revisit if

- Cross-language questions are measured to fail often in the first look, or the app gets a faster model.
