# Baseline retrieval report: FastAPI corpus, golden v1, dev split (#51)

**Result.** Vector-only retrieval (`configs/baseline.yaml`, e5-small, fixed 256-token chunks) has
**Recall@2000 = 0.9828** (θ = 0.5, n = 29). Hit@2000 is 1.0000 and MRR@10 is 0.7856. Recall at the default
budget is close to the ceiling, so this golden set has little room to show an improvement there.
Repeated and resumed runs stored identical traces for all 35 questions.

The four comparisons against this baseline are in
[`2026-12-23-retrieval-comparisons-fastapi-v1.md`](2026-12-23-retrieval-comparisons-fastapi-v1.md).

## Setup

| Item | Value |
|---|---|
| Code commit of all reported runs | `eca243092c4588d1cb3a8901e947855dda115ff8` (branch `exp/51-baseline-reports`; squash merge drops it from `dev`, it stays reachable through `refs/pull/203/head`) |
| Corpus | FastAPI docs `0.165.0`, commit `05e6df7e906c3decba377c37548019973f40bf15`, 159 documents, manifest verified |
| Collection | `exp-fastapi-v1`, `01a29f2c-5cb9-7a11-a0d7-10c41cd6902c` |
| Golden | `golden/fastapi/v1.jsonl`, v1, sha256 `d31713637a64b386ef32716583bce1142ceaa276e5033587b73ef6262a5bc77a` |
| Split | dev only (ADR-0024). The test split was not run |
| n | 35 questions: 29 with gold evidence (39 evidence quotes), 6 unanswerable with none |
| Index build | `01a29f5b-158c-7e7b-b789-9d9bcafc244b`: `fixed-2`, 256 tokens, overlap 32, 2,299 chunks (mean 247.8 tokens) |
| Embedder | `intfloat/multilingual-e5-small`, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| Config | `baseline`: vector, `retrieval_k` 20, `budget_tokens` 2000 |
| Config hash | `3938799c2966eaddfd64af247bf568cff5bc8a4e2f2bce36a072ff1866742d9f` |
| Run id | `01a29f69-9ec1-77d1-8864-58d8c9218822` |
| Environment | Python 3.12.12, numpy 2.5.5, psycopg 3.3.6, PostgreSQL 18.2 (pgvector 0.8.1 image), BM25 tokenizer version 2 |

The primary metric, Recall@B at B = 2000 and θ = 0.5 (PRD §10, EVAL-5 and EVAL-6), was fixed in
commit `36a182e` before the first run. Hit@B and MRR@10 are secondary. No LLM was called.

The PRD text (EVAL-12) mentions 36 dev questions; golden v1 has 35.

## Metrics

Retrieval metrics exclude the 6 unanswerable questions, so n = 29. Budget fill uses all 35.

### By token budget (θ = 0.5)

| Budget B | Recall@B | Hit@B | Budget fill (n = 35) |
|---|---|---|---|
| 500 | 0.6207 | 0.6552 | 0.5936 |
| 1000 | 0.8793 | 0.8966 | 0.8338 |
| 2000 | 0.9828 | 1.0000 | 0.9371 |
| 4000 | 1.0000 | 1.0000 | 0.9637 |

MRR@10 = 0.7856 (it does not depend on the budget).

### Sensitivity to the coverage threshold θ

Cells are Recall@B / Hit@B, n = 29.

| θ | B = 500 | B = 1000 | B = 2000 | B = 4000 | MRR@10 |
|---|---|---|---|---|---|
| 0.3 | 0.6207 / 0.6552 | 0.8793 / 0.8966 | 0.9828 / 1.0000 | 1.0000 / 1.0000 | 0.7856 |
| 0.5 | 0.6207 / 0.6552 | 0.8793 / 0.8966 | 0.9828 / 1.0000 | 1.0000 / 1.0000 | 0.7856 |
| 0.7 | 0.6207 / 0.6552 | 0.8793 / 0.8966 | 0.9828 / 1.0000 | 1.0000 / 1.0000 | 0.7856 |

The baseline numbers are the same at θ = 0.3, 0.5 and 0.7. On this build and golden set the
coverage rule does not change them.

### By question type (B = 2000, θ = 0.5)

| Type | n | Recall@B | Hit@B | MRR@10 |
|---|---|---|---|---|
| condition | 7 | 1.0000 | 1.0000 | 0.9048 |
| direct | 17 | 1.0000 | 1.0000 | 0.7029 |
| multi_passage | 5 | 0.9000 | 1.0000 | 0.9000 |
| unanswerable | 6 | n/a (no gold evidence) | n/a (no gold evidence) | n/a (no gold evidence) |

These groups are too small to support any claim about a difference between types.

## Determinism (EVAL-13)

Each pair below was compared per question on `det_hash` and on the stored stages with the `ms`
and other timing keys removed.

| Pair | Runs | Identical `det_hash` | Identical stages |
|---|---|---|---|
| Baseline, two fresh runs in separate processes | `01a29f69-9ec1-77d1-8864-58d8c9218822`, `01a29f69-a2b2-7732-bec8-f01e599a1bba` | 35/35 | 35/35 |
| Baseline, fresh vs interrupted after 11 and resumed | `01a29f69-9ec1-77d1-8864-58d8c9218822`, `01a29f69-a614-79a2-bd6b-f74ebd6e61ef` | 35/35 | 35/35 |
| BM25, two runs | `01a29f69-acae-7414-af28-32cbcb28f885`, `01a29f69-bccf-7b50-922a-182c34333036` | 35/35 | 35/35 |
| Hybrid RRF, two runs | `01a29f69-ccfa-7ba3-9231-003e07e4c3cf`, `01a29f69-ddf4-7195-8d86-e5c33ccd2f5a` | 35/35 | 35/35 |
| Vector + rerank, two runs | `01a29f69-ffa4-7510-a3f1-d09859c27f66`, `01a29f6a-d4e8-7ffd-8b86-6e5baa6d78df` | 35/35 | 35/35 |
| Structure build, two runs | `01a29f69-eef1-7b29-981e-4a75e3187204`, `01a29f69-f2ea-7b6f-b84b-38fa2cf7d781` | 35/35 | 35/35 |

How the resume was done: `backend/scripts/baseline51/interrupted_run.py` raises a `BaseException`
from the query embedder on the 12th question, which aborts the runner with 11 items stored. The
CLI then finished the run with `--resume` in a new process (24 items). This is an in-process abort,
not a `SIGKILL`. The automated form of the same gate is
`backend/tests/integration/test_determinism_gate.py`.

What this does and does not show:

- Runs read query vectors from the Postgres embedding cache, so repeat runs do not re-infer them.
  As a separate check, all 35 dev questions were embedded again with the model in a new process and
  35/35 vectors were bit-identical to the cached ones (same machine).
- The cross-encoder is not cached, so the two rerank runs did recompute their scores.
- Index builds were not rebuilt. Reproducibility of chunking and passage embedding is not tested here.
- Everything ran on one machine.

## Timings

Machine: 11th Gen Intel Core i5-1135G7, 8 threads, 23 GB RAM, CPU only. Other work, including an
index build, ran on it during part of the session, so treat all timings as indicative.

| Step | Time |
|---|---|
| Fixed build, 2,299 chunks | 362 s |
| Structure build, 2,821 chunks (2,751 embedded, 69 cache hits) | 321 s |
| Vector query with the query embedding computed, median / max (n = 35) | 43 ms / 7.9 s (the max includes loading the model) |
| Vector query with the query embedding cached, median / max | 5.9 ms / 8.9 ms |
| BM25 query, median / max | 2.2 ms / 3.5 ms |
| Rerank of 20 candidates, median / max | 1.38 s / 5.76 s (the max includes loading the model) |
| Whole run of 35 questions, wall clock: vector, cached queries | about 1 s |
| Whole run: BM25 or hybrid (includes building the in-memory BM25 index) | about 4 s; one later BM25 run, after `chunk_texts` stopped slicing in SQL, took about 1 s |
| Whole run: vector + rerank | about 55 s |

The first query timing comes from the first run on this build
(`01a29f64-90b7-7fe1-b327-98bc9ad11a62`, commit `36a182e`). Its traces have the same `det_hash` as
the reported baseline run for 35/35 questions.

## A bug found while running this

The first BM25 and hybrid runs (commit `36a182e`) failed on all 35 questions with
`invalid byte sequence for encoding "UTF8": 0xe2`. PostgreSQL 18.2, the version in the pinned
image, raises this when `substr` slices a toasted, non-ASCII column value; here `documents.text` of
the larger documents. It affects any query that slices document text, not only evaluation. It is
[fixed in 18.3](https://www.postgresql.org/docs/release/18.3/); upgrading the image is #204. Until
then this PR passes `text || ''` in the queries that slice in SQL (the returned text is unchanged),
and `chunk_texts` now reads each document once and slices in Python.
`tests/integration/test_multibyte_slices.py` covers both. All runs in both reports were made again
after the first fix.

## Limits

- n = 29 answerable questions. One question is about 3.4 points.
- Golden v1 is agent-curated and no human has reviewed it. The same model family wrote the
  questions and chose the evidence, which can inflate scores (see `golden/fastapi/README.md`, and
  the bias check in the comparisons report).
- One corpus, English only, dev split only. These numbers say nothing about the test split.

## Reproduce

Needs `docker compose up -d db`, the corpus in `corpus/fastapi` (`docs/corpus/fastapi.md`) and a
clean working tree. Run from `backend/`:

```bash
export EVIDENCERAG_EMBEDDER=e5
export EVIDENCERAG_DATABASE_URL=postgresql://evidencerag:evidencerag@localhost:5434/evidencerag
uv sync --extra model
uv run --extra model evidencerag migrate
# new database only:
uv run --extra model evidencerag fetch-corpus-a
uv run --extra model evidencerag ingest ../corpus/fastapi --collection exp-fastapi-v1
uv run --extra model python scripts/baseline51/build_indexes.py --collection exp-fastapi-v1

G=../golden/fastapi/v1.jsonl
B=01a29f5b-158c-7e7b-b789-9d9bcafc244b        # the fixed build id printed above

uv run --extra model evidencerag run --golden $G --config ../configs/baseline.yaml --build $B   # run twice
uv run --extra model python scripts/baseline51/interrupted_run.py --build $B --config ../configs/baseline.yaml --after 11
uv run --extra model evidencerag run --golden $G --config ../configs/baseline.yaml --resume <RUN_ID>
uv run --extra model evidencerag metrics <RUN_ID> --golden $G                                    # each run

uv run --extra model python scripts/baseline51/analyze.py \
  --run base1=<RUN_ID> --run base2=<RUN_ID> --run resumed=<RUN_ID> \
  --identical base1=base2 --identical base1=resumed --check-queries $G
```

A new database gets new collection, build and run ids.
