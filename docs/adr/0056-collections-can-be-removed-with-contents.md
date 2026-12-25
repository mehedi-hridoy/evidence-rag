# ADR-0056: A Collection Can Be Removed With Its Contents

- **Status:** Accepted (2026-12-25, under the user's standing delegation)
- **Date:** 2026-12-25
- **Relates to:** ADR-0029 (decision 2 partially superseded), ADR-0049, ADR-0027, ADR-0028

## Context

ADR-0029 refuses to delete a collection that holds anything. Uploading starts an index build, builds are never deleted, so in practice no used collection can ever leave the list. The user asked why old test collections still fill the picker; the Delete button could only answer 409.

The reasons behind ADR-0029 still hold: runs and traces must keep the documents, chunks and builds they refer to.

The web app also relies on the refusal. When an upload is given up, it deletes the collection it created and counts on a 409 if something was stored after all.

## Options considered

- **Hard delete with cascade:** frees storage, but destroys runs and traces and has to bypass the immutability triggers (rejected in ADR-0029).
- **Soft delete, always:** one meaning for DELETE, but the automatic cleanup above could then hide a collection that holds files.
- **Soft delete, only when asked for:** the caller says that contents go too. Two behaviours on one route.

## Decision

1. Migration `0013` adds `collections.deleted_at` (NULL = present).
2. `DELETE /collections/{id}` is unchanged: it deletes an empty collection and answers 409 `collection_not_empty` otherwise.
3. `DELETE /collections/{id}?with_contents=true` sets `deleted_at` on the collection and on all its chats in one transaction, then asks running answers in them to stop (as in ADR-0049). It answers 204, or 404 if the collection is missing or already deleted.
4. A deleted collection is "not found" for listing, rename, delete, upload, document list, index builds, new chats and the CLI's lookup by name. Creating a chat takes a share lock on the collection, so a chat cannot appear in a collection that is being deleted.
5. Documents, chunks, embeddings, builds, runs and traces stay. The workbench still shows runs over a deleted collection.
6. The Documents page uses `with_contents=true` behind its confirmation, which says that documents and chats go too.

## Consequences (trade-offs accepted)

- It hides data, it does not erase it. The UI says "removed from the app" and must not claim erasure. Storage is not freed.
- There is no undelete in the app. An operator can clear `deleted_at` in the database; chats deleted together share the collection's timestamp.
- An upload or build already running when the collection is deleted finishes, unseen.
- Every new query on collections must filter `deleted_at IS NULL`.
- Documents used by a build still cannot be deleted one by one (ADR-0029 decision 1).

## Revisit if

- Documents must really be erased (privacy) or storage becomes a problem. That needs a purge covering builds, runs and traces.
- Users ask for an undo.
