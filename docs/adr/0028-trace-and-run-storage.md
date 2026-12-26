# ADR-0028: Trace and Run Storage, Schema Versions and Determinism Comparison

- **Status:** Accepted
- **Date:** 2026-12-03

## Context

ADR-010 stores full traces and computes metrics afterwards, at the cost of "a stable schema version" for JSONB. EVAL-13 needs a test that runs the same retrieval config twice and asserts identical traces, yet traces hold timings and database IDs that always differ. PRD §6 gives `traces`, `runs`, `run_items (run_id, question_id)` and `metric_values (trace_id, metric, metric_version, params_hash)`, and §5 requires resumable runs. Recomputation after a golden-set bump (§10 preamble) must not overwrite values computed against the old version.

## Options considered

- **Fixed columns per stage:** typed and checked by the database, but every new stage needs a migration, and chat and eval traces vary in which stages they have.
- **One JSONB `stages` document with a version number:** matches the PRD, has one shape for chat and eval, and is cheap to extend. Its validity is enforced in Python, not by the database.
- **For determinism, a separate "deterministic copy" of each trace:** explicit, but it doubles storage. **Or a pure projection that drops volatile keys:** one rule, applied when comparing.

## Decision

1. **Trace row:** `traces (id uuidv7, origin, build_id, config_hash, query, rewritten_query, stages JSONB, schema_version int, det_hash text, created_at)`. `stages` follows PRD §6's trace shape. Phase 2 writes `vector` and `context`. Each stage key is optional, and an absent key means the stage did not run. Traces are immutable and are never rewritten in place. `traces.config_hash` and `runs.config_hash` both equal `pipeline_configs.config_hash` = `sha256_hex(canonical_json({"kind": "pipeline-config", "v": 1, "body": body}))`, the hash of the retrieval and answering config. This is not `index_builds.config_hash` (ADR-0027 §3). The index config is reached through `build_id`.
2. **Schema version policy:** it starts at `1` in `domain/trace.py` as `TRACE_SCHEMA_VERSION`. **Bump** when a key is removed or renamed, or when a value's type, unit or meaning changes. **No bump** for adding a new stage or a new optional key; readers must accept absent keys. Old versions are read through pure `upgrade_vN_to_vN+1` functions applied when loading. A reader given a version it does not know fails loudly.
3. **Serialisation:** traces are written with `canonical_json` (ADR-0027 §1). They contain no NaN or Inf (`allow_nan=False`). Floats are Python floats, and `canonical_json` turns `-0.0` into `0.0`. JSONB numeric does **not** round-trip every float byte for byte: it has no `-0.0`, and an exponent form such as `1e+20` loads back as an integer. So `det_hash` (§4) is computed once from the in-memory trace at write time and stored. It is never recomputed from a JSONB load. Hits reference chunks by chunk ID, which is stable within a build.
4. **Determinism projection:** `deterministic_view(stages)` is a pure function that removes every key named `ms`, ending in `_ms`, or ending in `_at`, and every `llm_call` reference (a row ID). It also leaves out `id` and `created_at` from the row. `det_hash = sha256_hex(canonical_json({"schema_version", "origin", "build_id", "config_hash", "query", "rewritten_query", "stages": deterministic_view(stages)}))`. The EVAL-13 test, and later run comparison, assert that `det_hash` is equal. Stochastic stages are equal under cache replay (EVAL-14), compared by `llm_calls` (model, prompt_hash), not by ID.
5. **Runs:** `runs (id, build_id, config_hash, dataset, dataset_version, split, git_commit, status, environment JSONB, created_at, finished_at)`. `git_commit` gets a `-dirty` suffix if the working tree is dirty. Status is one of `running`, `completed` or `incomplete`.
6. **Resumability:** creating a run inserts every `run_items (run_id, question_id, status='pending', trace_id NULL, error NULL)` row for the split in one transaction, which freezes the question list. The runner holds `pg_try_advisory_lock` on the run, so there is only one runner per run, and the lock dies with the connection. It processes items in `question_id` order. For each item, **one transaction** inserts the trace and sets the item `done` with `trace_id`. On error, the item is set `failed` with `error`. `run resume <id>` repeats this for `pending` items, and also `failed` items with `--retry-failed`. It refuses if `build_id`, `config_hash` or `git_commit` differ from the current ones.
7. **Metric values:** `metric_values (trace_id, metric, metric_version int, params_hash, params JSONB, value double precision NULL, computed_at)`, with the PRD key as the primary key. `params` contains **everything the metric reads besides the trace**: budget or k, plus the golden `dataset` and `dataset_version`. Recomputing against a new golden version therefore adds rows instead of colliding. `metric_version` is bumped whenever the output can change for any input. `NULL` means "not applicable" (for example recall on an unanswerable question). A missing row means "not computed". Writes use `ON CONFLICT DO NOTHING`, because values are pure functions of the key.

## Consequences (trade-offs accepted)

- One JSONB shape serves chat and eval, and the trace viewer reads one format. Errors in its structure are caught by Python tests, not by the database.
- `det_hash` makes reproducibility a SQL equality check. However, comparing traces across builds (or machines) compares chunk IDs, which are build-scoped, so the comparison is meaningful only within a build.
- Resuming after a crash loses at most the item that was in flight. A resume on different code is refused rather than producing a mixed run.
- This adds `det_hash`, `environment`, `params`, `created_at`, `finished_at` and `computed_at` beyond PRD §6. These are additions only.

## Revisit if

- Traces need comparing across builds. Then reference chunks by (document content_hash, ord).
- Upgrade functions pile up (more than about 3 versions). Then consider a one-off migration that writes new trace rows.
