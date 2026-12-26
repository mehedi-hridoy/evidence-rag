# ADR-0072: Longer Files in the Public Demo

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Supersedes in part: ADR-0069 decision 6 (60 passages a file, 60 a minute) and its daily numbers for passages

## Context

The demo refused files of more than 60 passages, about 12 pages. A search that can read a whole chapter (ADR-0070) needs
files that have chapters. Google's free plan embeds 100 texts a minute and 1,000 a day; every passage counts as one and
a question as one to three (ADR-0069 decision 5).

## Options considered

- **Keep 60.** Most real documents are refused.
- **150 passages.** Needs a second minute of the allowance, so the visitor waits over a minute.
- **85 passages, all within one minute,** with room for 5 questions of 3 texts. Chosen.

## Decision

1. At most 85 passages a file (about 17 pages of English), and 85 a minute.
2. A day: 170 passages for a visitor, 255 for a network, 540 for the whole site. With the default of 150 questions the
   worst case is 990 of 1,000. The deployment allows 300 questions: 840 if each needs one text, as most do, but up to
   1,440 if each needs three. Google then refuses, and the page says to try again.

## Measurement

On the live server, a PDF of 21 pages and 68 passages: 5.6 s to upload and read, 7.4 s to index.
Four questions on it: first words after 1.6 to 2.6 s, whole answer after 2.8 to 5.2 s. One run.

## Consequences (trade-offs accepted)

- Three visitors a day can use their full allowance, or six can add one file of the full size.
- Bangla counts more tokens; 85 long Bangla passages may come near the free limit of tokens a minute.
- While a file of 85 passages is indexed, about 15 texts a minute are left for questions.

## Revisit if

- The daily limit is reached often.
