# ADR-0072: Longer Files in the Public Demo

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Supersedes in part: ADR-0069 decision 6 (60 passages a file, 60 a minute) and its daily numbers for passages

## Context

The demo refused files of more than 60 passages, about 12 pages. A search that can read a whole chapter (ADR-0070) needs
files that have chapters. Google's free plan embeds 100 texts a minute and 1,000 a day; every passage and every question
counts as one.

## Options considered

- **Keep 60.** Most real documents are refused.
- **150 passages.** Needs a second minute of the allowance, so the visitor waits over a minute.
- **90 passages, all within one minute.** Chosen.

## Decision

1. At most 90 passages a file (about 18 pages of English), and 85 a minute.
2. A day: 180 passages for a visitor, 270 for a network, 600 for the whole site. With the 300 questions a day of the
   deployment, the worst case is 900 of 1,000.

## Measurement

On the live server, a PDF of 21 pages and 68 passages: 5.6 s to upload and read, 7.4 s to index. One run.

## Consequences (trade-offs accepted)

- Fewer than 7 visitors a day can use their full allowance.
- While a file of 90 passages is indexed, about 15 texts a minute are left for questions.

## Revisit if

- The daily limit is reached often.
