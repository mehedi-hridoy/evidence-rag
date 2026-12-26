# ADR-0071: PDFium for PDF Text

- Status: Accepted (2026-12-26)
- Date: 2026-12-26
- Supersedes in part: ADR-0019 (pdfplumber as the PDF library). The licence decision stays.
- Relates to: ADR-0054 (Poppler for Bangla pages, unchanged)

## Context

An upload to the demo took about 75 seconds, 60 of them reading the PDF. The free server has a tenth of a CPU, and
pdfplumber parses every character in Python.

## Options considered

- **pdfplumber on fewer pages.** The visitor's file is then only partly readable.
- **PyMuPDF.** Fast, but AGPL (ADR-0019).
- **Poppler for every page.** Fast and already installed on the server, but a system package that every contributor would need.
- **PDFium through `pypdfium2`.** Permissive licences (Apache-2.0/BSD-3), a compiled library inside the wheel. Chosen.

## Decision

`adapters/parsers/pdf.py` reads the text with `pypdfium2`. Chapters come from the bookmarks or the printed table of contents, as before. The parser
version is `pdf-0.4.0`. pdfplumber is removed. Parsing stays in its own process with time and memory limits.

## Measurement

A comparison by hand (the script is not in the repository, because the files are private): on 9 local PDFs it used 8 to 29 times less CPU, shared 98 to 100% of the words with the old output and found the same
chapters.

## Consequences (trade-offs accepted)

- A file uploaded again after this gets new text and new positions. Stored documents and their citations do not change.
- A crash in native code is possible with a broken file. It ends the worker process, not the server.
- Tables are plain lines of text, as before.

## Revisit if

- Table structure is needed.
