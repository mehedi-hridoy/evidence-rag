# ADR-0034: Lexical retrieval with a hand-written BM25, in memory per index build

- Status: proposed
- Date: 2026-12-12

## Context
RET-2 needs BM25 with k1, b and tokenizer options; PRD §12 ADR-005 chose "own inverted
index, in memory, built from an index build's chunks". This ADR fixes the details that
ADR-005 leaves open: tokenizer, index lifetime and storage, scoring formula, defaults and
tie-breaking, so BM25 is deterministic (EVAL-13) and comparable with vector search.
Target scale: about 10^4 chunks per build (~3M tokens).

## Options considered
1. **Postings in a Postgres table** (`bm25_postings(build_id, term, chunk_id, tf)`), written at
   build time, scored in SQL. Survives restarts and is shared across processes, but ~1-2M rows per
   build, scoring moves into SQL (not the hand-written core), and the table must be rebuilt when
   tokenizer options change.
2. **In memory, rebuilt lazily from the build's chunks**, cached per process by
   `(build_id, tokenizer options)`. Builds are immutable (ADR-0027), so a cached index is never stale.
3. Postgres FTS (`ts_rank`) or `rank_bm25`: rejected by ADR-005 (not BM25 / not hand-written).

## Decision
Option 2.
- **Tokenizer** (`core/lexical/tokenize.py`, `TOKENIZER_VERSION = 1`): NFKC normalise, `casefold()`,
  tokens are maximal runs of `[^\W_]+` (Unicode letters and digits; `_`, `-`, `.` split, so
  `max_length` -> `max`, `length`). One option: `stopwords: "none" | "english"`, default `"none"`;
  `"english"` is Lucene's fixed 33-word list. Default is none because the list contains `no`/`not`,
  which matter for condition and exception questions. No stemming in v1.
- **Index** (`core/lexical/bm25.py`): input is `(chunk_id, text)` in `(document_id, ord)` order;
  stores per-term postings `(doc_index, tf)`, document lengths and `avgdl`. k1 and b are
  query-time parameters, so one index serves every k1/b.
- **Scoring:** Okapi BM25 with the non-negative Lucene IDF
  `idf = ln(1 + (N - df + 0.5) / (df + 0.5))`,
  `score = sum over unique query terms of idf * tf*(k1+1) / (tf + k1*(1 - b + b*dl/avgdl))`.
  Query terms are deduplicated and summed in first-occurrence order (fixed float order).
  Defaults **k1 = 1.2, b = 0.75** (Lucene/Elasticsearch defaults). Validation: k1 > 0, 0 <= b <= 1.
- **Ranking:** only chunks with score > 0; sort by score desc, ties by input position (=
  `document_id, ord`, the same tie rule as `vector_search`). An empty token list returns no hits.
- **Lifetime:** `services/lexical_index.py` keeps an LRU of at most 4 indexes per process, built
  on first use with `asyncio.to_thread`, one build per key at a time (per-key `asyncio.Lock`).
  Chunk text is sliced from the build's document text by chunk offsets (chunks store no text).

## Consequences (trade-offs accepted)
- First BM25 query on a build pays an index build (~1-3 s at 10^4 chunks; memory ~20-50 MB per index).
  It is logged, not traced: the `bm25` stage `ms` is scoring time only.
- Each worker process holds its own copy; fine for one local process and the eval CLI.
- No migration. Tokenizer options and k1/b are pipeline config keys, so they are in the config
  hash (ADR-0035). Changing tokenizer behaviour bumps `TOKENIZER_VERSION`, which is written into
  every `bm25` stage (`tokenizer_version`) and the run `environment`, so traces stay attributable.

## Revisit if
Index build exceeds 5 s or memory 200 MB per build, more than one worker serves chat, or a
stemmer/identifier-aware tokenizer wins on dev with an interval excluding zero.
