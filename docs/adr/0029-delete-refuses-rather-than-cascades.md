# ADR-0029: Deleting Documents and Collections Refuses Rather Than Cascades

- **Status:** Accepted (2026-12-11, by the user; decision 2 partially superseded by ADR-0056)
- **Date:** 2026-12-11

## Context

ING-1 asks for collections to be deleted. ADR-0020 §4 gives `documents -> collections` an `ON DELETE RESTRICT` key, so `DELETE /collections/{id}` returns 409 `collection_not_empty` while the collection still has documents. Before this ADR there was no way to delete a document, so a collection that had ever held a document could never be deleted (issue #58).

Builds and evaluation records depend on documents. Under ADR-0027, builds are immutable and are kept, and `index_build_documents (build_id, document_id)` references `documents (id, collection_id)` with `ON DELETE RESTRICT`. `chunks` reference that membership, and `index_builds` reference the collection, both with RESTRICT (migration 0003). Under ADR-0028, traces and runs reference `build_id`, and `det_hash` and run comparison (EVAL-13, ADR-010) assume that a build's inputs still exist. If a document were deleted from under a build, `doc_set_hash` could no longer be recomputed and every run citing that build would become unexplainable.

## Options considered

- **Refuse (RESTRICT everywhere, no cascade):** `DELETE /collections/{cid}/documents/{did}` deletes a document only when no build references it. Otherwise it returns 409 `document_in_use`. A collection can be deleted once it has no documents and no builds. The database enforces this, so the check has no race with a build that starts at the same moment. It costs nothing extra, but anything that has been built becomes permanent.
- **Cascade:** deleting a collection or document also removes its builds, chunks, embeddings, traces, runs and metric values. Cleanup is easy, but one request silently destroys evaluation history. It also conflicts with ADR-0027 (builds are immutable and kept) and ADR-0028 (traces are immutable). The cascade would need to bypass the immutability triggers.
- **Soft delete (`deleted_at` column, hidden from listings and new builds):** users get a "delete" that always works, and history survives. However, every query on documents and collections then needs a filter, the uniqueness rules (ADR-0025 idempotent uploads, collection names) must decide whether deleted rows count, and the data is never actually removed. That is a lot of surface area for a single-user v1.

## Decision

Refuse. Deletes never cascade.

1. `DELETE /api/v1/collections/{collection_id}/documents/{document_id}` returns 204 when it deletes the row. It returns 404 `collection_not_found` or `document_not_found` when nothing matches, and the delete is scoped by `collection_id`, so a document in another collection gives 404. It returns 409 `document_in_use` (not retryable) when a foreign key blocks the delete.
2. `DELETE /api/v1/collections/{id}` keeps ADR-0020 §4: 409 `collection_not_empty` while any documents, builds or other rows reference it.
3. The service maps `RestrictViolation` and `ForeignKeyViolation` to the 409 error. It never checks for references in a separate query first: the database constraint is the single source of truth.

## Consequences (trade-offs accepted)

- After a collection has an index build, neither the collection nor that build's documents can be deleted in v1, because builds are never deleted (ADR-0027). Ingestion starts a build (ING-6), so in practice only collections that were never ingested, and documents that no build has used, can be deleted. A failed build also pins its documents.
- Storage only grows. This is acceptable at the v1 scale of tens of thousands of chunks (the same trade-off as ADR-0027).
- Evaluation history cannot be lost through the API, so reproducibility (ADR-009, ADR-010) does not depend on users being careful.
- Every new table that references documents, builds or collections must use `ON DELETE RESTRICT` (or the default NO ACTION), never CASCADE, or this guarantee leaks. Schema review must check this.

## Revisit if

- Users need to remove a built collection, for example for disk space, privacy or a mistaken upload. The likely answer is an explicit, separate "purge" operation for builds, with its own ADR superseding ADR-0027's "builds are kept". It should not be a cascade on the existing endpoints.
- A legal or privacy requirement to erase document text appears. Then the text would have to be removed while the hashes are kept.
