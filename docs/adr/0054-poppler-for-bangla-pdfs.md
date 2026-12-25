# ADR-0054: Poppler Extracts the Text of Bangla PDFs

- Status: Accepted (2026-12-25)
- Date: 2026-12-25
- Extends: ADR-0019 (pdfplumber remains the PDF library)

## Context

pdfplumber (pdfminer.six) garbles Unicode Bangla: vowel signs come out reordered and letters are lost, so answers over such documents are wrong. On the same Chromium-made PDF, pypdfium2 inserted spaces inside words and `pdftotext -raw` (Poppler 24.02) was exact.

## Options considered

1. pdfplumber with our own reordering of Bengali glyphs: cannot restore lost letters.
2. pypdfium2: splits words.
3. PyMuPDF: AGPL, rejected in ADR-0019.
4. Poppler's `pdftotext`, run as a separate program.

## Decision

Option 4, page by page: only a page whose pdfplumber text contains Bengali-block characters takes Poppler's text. Every other page, including English and table pages of a mixed document, keeps pdfplumber's text. pdfplumber still does the page limit, encryption and legacy-font checks. `pdftotext -raw` runs without a shell, reads the file from an unnamed temporary file, has a time and output limit, inherits the parse worker's memory ceiling (ADR-0051) gets only `PATH` and a UTF-8 locale as environment, and dies with the worker. The server logs why it failed, without document content. If it is missing or fails, the upload is rejected; garbled text is never stored.

Licensing: Poppler is GPL. It is executed as a separate program and is not linked, so the project code stays MIT. The image ships it as the unmodified distribution package `poppler-utils`.

## Consequences (trade-offs accepted)

- A new system dependency (`poppler-utils`) in the image, in CI and on development machines.
- Such a PDF is read twice. `-raw` follows content-stream order, which may differ from visual order in multi-column layouts.
- The text depends on the installed Poppler version, which `parser_version` does not record.
- Documents already stored garbled are not repaired. Re-uploading to the same collection returns the old row (ADR-0025); delete it first, or, if a build uses it (ADR-0029), upload to a new collection.

## Revisit if

- A Python library with a permissive licence extracts Bangla correctly.
- Poppler output is wrong for real Bangla documents, or OCR is brought into scope.
