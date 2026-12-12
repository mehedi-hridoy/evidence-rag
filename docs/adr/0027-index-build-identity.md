# ADR-0027: Index-Build Identity, Immutability and the Active Build

- **Status:** Accepted
- **Date:** 2026-12-03

## Context

ING-4 says an index build is defined by (document set hash, parser versions, chunker config, embedding model and revision), that builds are immutable, and that a collection has one active build. PRD §6 gives `index_builds` the columns `doc_set_hash` and `config_hash`, and runs record `build_id` (ADR-010). A hash is only useful if every engineer computes it the same way and it covers everything that changes the chunks or vectors. That includes code changes to the hand-written chunker, which a config dict alone does not show.

## Options considered

- **One hash over everything:** simple. However, it cannot answer "which builds used the same chunker and embedder on different document sets", which is the main comparison across corpora.
- **Two hashes, documents and configuration, with the build keyed by both:** matches the PRD columns, and either hash can be queried on its own.
- **Immutability enforced by convention only:** the repository simply has no update methods. This is cheap, but one stray `UPDATE` silently breaks every run that cites the build.
- **Convention plus triggers:** about 20 lines of SQL give a guarantee the database enforces.

## Decision

1. **Canonical JSON:** first, normalise the object recursively: `-0.0` becomes `0.0`, and every float with an integer value becomes an `int`, so `1` and `1.0` serialise the same. Then `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")`, hashed with SHA-256 and written as lowercase hex. It lives in `domain/canonical.py` (`canonical_json`, `sha256_hex`) and is shared with ADR-0028. Configs use only integers, strings, booleans, lists and objects. Floats are allowed only where a config truly needs them.
2. **`doc_set_hash`** is the hash of `{"kind": "doc-set", "v": 1, "documents": [[content_hash, parser_version], ...]}`, with the list sorted. This puts the parser versions in, per document. Filenames and IDs are left out: they do not change the text.
3. **`config_hash`** is the hash of `{"kind": "index-build-config", "v": 1, "chunker": {"name", "version", ...all chunker params}, "embedder": {"model", "revision", "query_prefix", "passage_prefix", "max_seq_length": 512, "dim": 384}}`. Every chunker module (`core/chunking/fixed.py`, `core/chunking/structure.py`) exports a `VERSION: str` constant. It goes into `config_hash` as `chunker.version`, and it is bumped whenever the chunker's output can change for any input, like `parser_version` (ING-2). Bumping `"v"` changes every hash, so it is bumped only when this definition changes.
4. **Identity and idempotence:** the table has `status` (`building`, `ready`, `failed`) and a partial unique index `(collection_id, doc_set_hash, config_hash) WHERE status <> 'failed'`. `INSERT ... ON CONFLICT DO NOTHING RETURNING id`, then a `SELECT`. Rebuilding the same identity returns the existing build, whether it is building or ready. A failed build stays for diagnosis, and a retry inserts a new row.
5. **Membership:** `index_build_documents (build_id, document_id)` records the documents of the collection when the build starts. This way `doc_set_hash` can be recomputed and checked, even for a document that produced no chunks.
6. **Immutability:** triggers reject (a) any `UPDATE` of an `index_builds` row other than `building` to `ready` or `failed` with `finished_at`, and (b) any change to `chunks` or `index_build_documents` unless the parent build is `building`. Documents used by a build cannot be deleted (foreign keys with `ON DELETE RESTRICT`, as in ADR-0020 §4). Rows also record non-hashed metadata: `created_at`, `finished_at`, and `environment` (JSONB with the torch, transformers and sentence-transformers versions).
7. **Active build:** `collections.active_build_id` (one column, so at most one active build) has a composite foreign key `(active_build_id, id) -> index_builds (id, collection_id)`, which needs `UNIQUE (id, collection_id)` on `index_builds`, so it can only point at a build of the same collection. The service sets it only to a `ready` build. A build started by ingestion becomes active when it is ready. CLI experiment builds become active only with `--activate`.

## Consequences (trade-offs accepted)

- A bug fix in a chunker that does not bump the module's `VERSION` silently reuses the old build. The review checklist must ask about it.
- Library-version drift is recorded but not hashed (ADR-0026 §6). Two machines can produce the "same" build with vectors that differ in the last bits.
- Builds are kept, never deleted, in v1. Storage grows with each experiment, which is acceptable at tens of thousands of chunks.
- This adds one table, `index_build_documents`, and three columns (`status`, `finished_at`, `environment`) beyond PRD §6. These are additions, not changed decisions.

## Revisit if

- Builds need garbage collection, or documents need deleting while old builds remain.
- Documents become re-parseable in place. Then `documents.text` is no longer immutable and doc_set_hash needs a text hash.
