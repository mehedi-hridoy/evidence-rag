# ADR-0035: Hybrid retrieval with RRF: config keys and trace stages

- Status: proposed
- Date: 2026-12-12

## Context
RET-3 and PRD §12 ADR-006 fix the fusion method (RRF, k = 60). Open: how a pipeline config
selects vector, BM25 or hybrid (ADR-0033 flat keys, one strict parser, normalized body is hashed),
what each stage writes into the trace (RET-6, ADR-0028), and which hits metrics score.

## Options considered
1. Nested config (`retrieval: {kind, bm25: {...}}`): reads well, but ADR-0033 says nested keys
   need a versioned hash. Rejected for now.
2. Flat keys, every key always filled in: simple, but a vector config would hash differently
   for a `bm25_k1` it never uses, so equal behaviour gets different hashes.
3. **Flat keys, filled in only where they apply; a key that does not apply is rejected.**

## Decision
Option 3, elaborating ADR-0033 (supersedes nothing).
- **Keys** (`domain/pipeline.py`):

  | key | applies to | type, default |
  |---|---|---|
  | `retriever` | all | `"vector"` \| `"bm25"` \| `"hybrid"`, default `"vector"` |
  | `retrieval_k` | all | int >= 1, 20: length of the final ranking |
  | `bm25_k1`, `bm25_b` | bm25, hybrid | float, 1.2 and 0.75 (ADR-0034) |
  | `bm25_stopwords` | bm25, hybrid | `"none"` \| `"english"`, `"none"` |
  | `vector_k`, `bm25_k` | hybrid | int >= 1, 50 each: depth of each list fed to RRF |
  | `rrf_k` | hybrid | int >= 1, 60 |

  In single-retriever mode the retriever's depth is `retrieval_k`. Floats are stored as floats.
  `normalize_pipeline_config` reads `retriever` first, fills the defaults that apply, and raises
  `ValueError("bm25_k1 does not apply to retriever 'vector'")` for the others.
- **Typed view:** a frozen `RetrievalConfig` in `domain/pipeline.py`, used by `ChatConfig`
  (field `retrieval`) and by the run executor (replacing `services/runs.RetrievalConfig`).
- **RRF** (`core/retrieval/rrf.py`): `score(d) = sum_r 1/(rrf_k + rank_r(d))`, summed in list
  order (vector, then bm25); sort by score desc, ties by first appearance when walking the lists in
  that order; truncate to `retrieval_k`; ranks renumbered from 1. Works over any number of lists.
- **Trace stages** (no schema bump; ADR-0028 §2 allows new optional stages):
  `vector {hits, ms}` and `bm25 {hits, ms, tokenizer_version}` for each retriever that ran, with its
  own ranks and native scores; `fused {hits, ms}` only for hybrid, scores = RRF scores. The PRD §6
  name `fused` is used, not `fusion`.
- **Final ranking** = `fused` if present, else the single retriever stage. It feeds context
  selection and is what metrics score (`Trace.ranked_hits()`), so `metric_version` is unchanged
  (vector-only traces score identically).

## Consequences (trade-offs accepted)
- Adding `retriever` changes the normalized body, so every config hash changes once (ADR-0033
  accepts this). Runs created before cannot be resumed; there is no production data. Stored
  `pipeline_configs` rows keep their hash; read back they behave as `retriever: vector`, as before.
- Switching a config's retriever means removing keys that no longer apply. Strict on purpose.
- Hybrid embeds the query even when BM25 alone would rank; it is needed for the vector list.

## Revisit if
A reranker (RET-4) or weighted fusion is added (then consider nested, versioned config), or a
config needs the same retriever twice in one fusion.
