# ADR-0061: Chapters and Overviews of Books

- **Status:** Accepted (2026-12-25, by the tech-lead agent under the user's standing delegation)
- **Date:** 2026-12-25
- **Relates to:** ADR-0050 (fixed replies), ADR-0060 (overviews)
- **Supersedes:** only the limits "File / request", "Pages per PDF", "Reading one file" and "One upload request" of ADR-0051

## Context

Tried with real books of 16 to 914 pages:

- "Tell me about chapter 1" and "tell me about this book" were refused. No passage is close to "chapter 1", and a PDF section knew only its page number.
- The overview of a 211-page memoir was built from eight unrelated passages (about 1% of the text). The model joined them into a story and stated that the author had received a death sentence, which is false.
- Of the 31 books tried, 18 have more than 500 pages and 8 are over 20 MiB.

## Options considered

- **Search for "chapter 1":** matches the contents page and cross-references, not the chapter.
- **Let the model find chapters when a file is added:** works for any layout, but costs minutes of CPU per book.
- **Use the PDF's bookmarks, then its printed contents page:** exact when present, no model, nothing for a book with neither.
- **For overviews, summarise every chapter and merge:** the best coverage, but tens of minutes per book on a laptop.

## Decision

1. The PDF parser (`pdf-0.3.0`) names each page's chapter: heading path `("Chapter 1: Title", "Page 5")`. It uses the bookmarks at the level that holds the numbered chapters. Without bookmarks it uses the printed contents page, matched to PDF pages by the numbers printed on them. Without either, the path stays `("Page 5",)`. The text does not change.
2. A message that asks only for a chapter ("tell me about chapter 1") is an overview (ADR-0060) of that chapter's passages. "What does chapter 2 say about ARP" is still searched.
3. "List the chapters" and "what books do you have" get a fixed reply from stored data. So does a chapter that does not exist, or a book whose chapters are unknown: the reply says which.
4. The overview of one document that does not fit reads its introduction without gaps (up to half the budget), then the openings of its chapters, or evenly spaced passages if they are unknown. The prompt says that the passages are a sample and that they must not be joined into one story.
5. Markdown headings that say "Chapter 2" count as chapters. In a text or Markdown file without them, a chapter request is searched like any question.
6. A file can be named by the start of its title ("Gray Hat Python").
7. Limits: 50 MiB per file, 51 MiB per request, 1,200 pages, 400 s to read one file, 480 s per upload request. The text ceiling (4,194,304 characters) and the 1 GiB worker memory stay.

## Consequences (trade-offs accepted)

- Chapters of files added before this version stay unknown. Adding the same file to the same collection keeps the old copy, so it must be deleted first or added to a new collection.
- A 914-page book took 144 s to read on a busy laptop, and it must then be indexed; the person waits minutes.
- Up to three large requests can hold about 150 MiB of files in memory.
- An overview still reads a small part of a long book, and the app says so.

## Revisit if

- Uploads of long books are common enough to need a background queue, or many books have neither bookmarks nor a readable contents page.
