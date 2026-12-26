# ADR-0025: Duplicate Uploads Are Idempotent; Request Validation Returns 422

- **Status:** Accepted
- **Date:** 2026-12-02
- **Supersedes:** ADR-0020 §3, only its consequence "translate duplicate document violations into HTTP 409 `duplicate_document`". The `UNIQUE (collection_id, content_hash)` constraint stands.

## Context

ING-1 (#15) uploads several files in one request and stores them in **one transaction**: if any file fails, none are stored. The issue also requires re-uploading an identical file to be idempotent with a clear response. ADR-0020 maps a duplicate to 409, which would make one already-stored file abort the whole batch, so re-uploading a corpus folder with one new file could never succeed. Separately, PRD §8 lists "400 validation" alongside 422, while FastAPI reports request validation as 422.

## Options considered

1. **409 `duplicate_document` for the request (ADR-0020):** simple, but breaks batch re-upload and is not idempotent.
2. **Skip duplicates silently:** idempotent, but the client cannot tell stored from skipped files.
3. **Per-file outcome in a 200 response:** each file reports `status: "created" | "duplicate"` with the document ID (the existing one for duplicates). Uses `INSERT ... ON CONFLICT (collection_id, content_hash) DO NOTHING RETURNING id`, then a `SELECT` of the existing ID.

For validation: **400** (as PRD §8 literally lists) versus **422** everywhere (FastAPI's default, one code for "request well-formed but invalid").

## Decision

1. Option 3. A duplicate is a per-file result, never an error. The upload returns 200 with outcomes in request order; the same bytes twice in one request give `created` then `duplicate` of the first. The same bytes in another collection are `created`.
2. All request validation errors (body, query, path, form, invalid cursor) return **422 `validation_error`** in the PLT-4 envelope. `parse_failed` is also 422. 400 is not used for validation.

## Consequences (trade-offs accepted)

- Re-uploads are safe and repeatable; the database constraint still guarantees no duplicate rows, including under concurrent uploads (READ COMMITTED waits for the conflicting insert, then the `SELECT` sees it).
- Clients must read per-file `status` rather than the HTTP status to learn what was stored.
- Duplicates are still parsed before the transaction, which costs CPU but keeps the all-or-nothing check simple.
- PRD §8's "400 validation" is read as 422; the frontend handles one validation status.

## Revisit if

- Uploads become background ingestion jobs (ING-6) and outcomes move to job status.
- A client needs to distinguish "already present" as an error, e.g. a strict import mode.
