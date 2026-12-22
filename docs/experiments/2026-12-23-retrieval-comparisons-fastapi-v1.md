# Retrieval comparisons against the vector baseline: FastAPI golden v1, dev (#51)

**Result.** None of the four changes (BM25, hybrid RRF, reranking, structure chunking) shows a
detectable difference from the vector baseline on the primary metric, Recall@2000. None does on
Hit@2000 or MRR@10 either. This does not show that they are equivalent: n = 29, and the baseline
is already at Recall@2000 = 0.9828.

Setup, corpus, golden file, determinism and limits of the baseline:
[`2026-12-23-baseline-fastapi-v1.md`](2026-12-23-baseline-fastapi-v1.md). Code commit of all runs:
`eca243092c4588d1cb3a8901e947855dda115ff8`. Dev split, 35 questions, of which 29 have gold
evidence and 6 (unanswerable) have none and are excluded from every number here.

## Method

- Paired on the same questions (`services/compare.compare_runs`, ADR-0036): 95% percentile
  bootstrap (10,000 resamples, seed 0) on candidate minus baseline, exact McNemar on Hit@B, and
  wins / losses / ties per question.
- An interval that includes zero (a bound of exactly zero counts) is reported as "no detectable
  difference" (EVAL-12).
- Primary metric: Recall@B, B = 2000, θ = 0.5, fixed before the runs. Everything else is secondary
  or exploratory.
- **Four comparisons share one baseline and no multiplicity correction was applied.** The other
  budgets, θ values and metrics add more looks on top of that.
- The service refused no pair, including the structure pair, which uses a different index build.

## Primary: Recall@2000 (n = 29)

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.9828 | 0.8966 | -0.0862 [-0.2069, +0.0172] | 1/3/25 | 3/0, p=0.2500 | no detectable difference |
| Hybrid RRF | 0.9828 | 0.9655 | -0.0172 [-0.1034, +0.0517] | 1/1/27 | 1/0, p=1.0000 | no detectable difference |
| Vector + rerank | 0.9828 | 0.9828 | +0.0000 [+0.0000, +0.0000] | 0/0/29 | 0/0, p=1.0000 | no detectable difference |
| Structure chunks | 0.9828 | 0.9655 | -0.0172 [-0.1034, +0.0517] | 1/1/27 | 1/0, p=1.0000 | no detectable difference |

## Secondary

### Hit@2000 (n = 29)

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 1.0000 | 0.8966 | -0.1034 [-0.2414, +0.0000] | 0/3/26 | 3/0, p=0.2500 | no detectable difference |
| Hybrid RRF | 1.0000 | 0.9655 | -0.0345 [-0.1034, +0.0000] | 0/1/28 | 1/0, p=1.0000 | no detectable difference |
| Vector + rerank | 1.0000 | 1.0000 | +0.0000 [+0.0000, +0.0000] | 0/0/29 | 0/0, p=1.0000 | no detectable difference |
| Structure chunks | 1.0000 | 0.9655 | -0.0345 [-0.1034, +0.0000] | 0/1/28 | 1/0, p=1.0000 | no detectable difference |

### MRR@10 (n = 29)

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | Verdict |
|---|---|---|---|---|---|
| BM25 | 0.7856 | 0.6563 | -0.1293 [-0.3132, +0.0489] | 7/13/9 | no detectable difference |
| Hybrid RRF | 0.7856 | 0.8325 | +0.0469 [-0.0821, +0.1676] | 7/3/19 | no detectable difference |
| Vector + rerank | 0.7856 | 0.8592 | +0.0736 [-0.0632, +0.2115] | 8/4/17 | no detectable difference |
| Structure chunks | 0.7856 | 0.8011 | +0.0155 [-0.0960, +0.1282] | 5/6/18 | no detectable difference |

## Reading each comparison

- **BM25.** Lower point estimate on all three metrics. On the primary metric it loses on three
  questions (`fa-034`, `fa-047`, `fa-052`) and gains on one (`fa-020`, half of its evidence). The
  interval still includes zero.
- **Hybrid RRF.** Near the baseline on Recall@2000 (one question up, one down) with a higher MRR@10
  point estimate. Neither is detectable.
- **Vector + rerank.** Recall@2000 is the same on all 29 questions. MRR@10 and Recall@1000 are
  higher as point estimates (Recall@1000: two wins, no loss), with lower bounds at or below zero.
  It costs a median of about 1.4 s per query on this CPU, against about 6 ms for vector search with
  a cached query embedding.
- **Structure chunks.** Near the baseline at B = 2000. It has the largest point gain at B = 500,
  where the lower bound is exactly zero. Its chunks are smaller (mean 190.6 tokens against 247.8),
  so more of them fit in a budget; comparing at an equal token budget is the intended rule
  (ADR-012).

## Smaller budgets (exploratory)

The baseline has more room at 500 and 1000 tokens. These were not pre-selected and do not replace
the primary result.

### Recall@500 (n = 29)

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.6207 | 0.5345 | -0.0862 [-0.3448, +0.1724] | 6/9/14 | 9/6, p=0.6072 | no detectable difference |
| Hybrid RRF | 0.6207 | 0.7241 | +0.1034 [-0.0690, +0.2759] | 5/2/22 | 2/5, p=0.4531 | no detectable difference |
| Vector + rerank | 0.6207 | 0.7241 | +0.1034 [-0.1034, +0.3103] | 7/4/18 | 4/7, p=0.5488 | no detectable difference |
| Structure chunks | 0.6207 | 0.7586 | +0.1379 [+0.0000, +0.3103] | 5/1/23 | 1/5, p=0.2188 | no detectable difference |

### Recall@1000 (n = 29)

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.8793 | 0.7241 | -0.1552 [-0.3621, +0.0517] | 3/8/18 | 7/3, p=0.3438 | no detectable difference |
| Hybrid RRF | 0.8793 | 0.8793 | +0.0000 [-0.1724, +0.1724] | 3/3/23 | 3/3, p=1.0000 | no detectable difference |
| Vector + rerank | 0.8793 | 0.9483 | +0.0690 [+0.0000, +0.1724] | 2/0/27 | 0/2, p=0.5000 | no detectable difference |
| Structure chunks | 0.8793 | 0.8966 | +0.0172 [-0.1207, +0.1552] | 3/2/24 | 2/2, p=1.0000 | no detectable difference |

## All configurations (Recall@B at θ = 0.5, n = 29)

| Configuration | B = 500 | B = 1000 | B = 2000 | B = 4000 | MRR@10 |
|---|---|---|---|---|---|
| Baseline (vector) | 0.6207 | 0.8793 | 0.9828 | 1.0000 | 0.7856 |
| BM25 | 0.5345 | 0.7241 | 0.8966 | 0.9310 | 0.6563 |
| Hybrid RRF | 0.7241 | 0.8793 | 0.9655 | 1.0000 | 0.8325 |
| Vector + rerank | 0.7241 | 0.9483 | 0.9828 | 1.0000 | 0.8592 |
| Structure chunks (vector) | 0.7586 | 0.8966 | 0.9655 | 1.0000 | 0.8011 |

## Sensitivity

All 144 comparisons the script computed (3 metrics, 4 budgets, 3 θ values, 4 candidates) are
"no detectable difference" (144/144). θ changes none of the Recall or Hit values above; it only
moves the structure run's MRR@10 (0.8011 at θ = 0.5, 0.7839 at θ = 0.7). These are not
independent tests.

## Runs

| Configuration | Config hash | Build | Run |
|---|---|---|---|
| Baseline (vector) | `3938799c2966eaddfd64af247bf568cff5bc8a4e2f2bce36a072ff1866742d9f` | `01a29f5b-158c-7e7b-b789-9d9bcafc244b` | `01a29f69-9ec1-77d1-8864-58d8c9218822` |
| BM25 | `41ced6e22094d2748536d75b6e393b07572410a590e3277c82254ba25972518d` | `01a29f5b-158c-7e7b-b789-9d9bcafc244b` | `01a29f69-acae-7414-af28-32cbcb28f885` |
| Hybrid RRF | `98c40be2423e2d67ab9bb6cd4d7c61dac92b0e985fd367535fcc2336f5fac209` | `01a29f5b-158c-7e7b-b789-9d9bcafc244b` | `01a29f69-ccfa-7ba3-9231-003e07e4c3cf` |
| Vector + rerank | `26dcba12e9ca33029ef234166473ad6de6303a13746d6d094c639ac28ce9bc49` | `01a29f5b-158c-7e7b-b789-9d9bcafc244b` | `01a29f69-ffa4-7510-a3f1-d09859c27f66` |
| Structure chunks (vector) | `3938799c2966eaddfd64af247bf568cff5bc8a4e2f2bce36a072ff1866742d9f` | `01a29f60-9b61-72c8-9a40-4d494f206fc8` | `01a29f69-eef1-7b29-981e-4a75e3187204` |

The structure run uses `configs/baseline.yaml` (same config hash as the baseline) on a
`structure-2` build (256 tokens, overlap 32, 2,821 chunks). The `build` CLI only offers the fixed
chunker, so that build was made by calling `build_index` with
`StructureChunkerConfig(chunk_tokens=256, overlap_tokens=32)`;
`backend/scripts/baseline51/build_indexes.py` is the cleaned-up form of the script used. The
reranker is `cross-encoder/ms-marco-MiniLM-L6-v2`, revision
`233902d25c440f23af6f7d6e94d2946bac0bee0a`, over the top 20.

## Limits

- n = 29; one question is about 3.4 points. Effects of a few points cannot be detected.
- Ceiling: the baseline hits every question at B = 2000, so Hit@2000 cannot improve.
- Golden v1 is agent-curated, not human-reviewed. Questions written from the evidence tend to share
  words with it, which could favour lexical matching or any retriever; the size of that bias is
  unknown.
- One corpus, English only, one embedder, one chunk size, default BM25 and RRF parameters with no
  tuning.

## Reproduce

Environment and builds as in the baseline report. From `backend/`, with a clean tree:

```bash
G=../golden/fastapi/v1.jsonl
B=01a29f5b-158c-7e7b-b789-9d9bcafc244b   # fixed
S=01a29f60-9b61-72c8-9a40-4d494f206fc8   # structure
for c in baseline bm25 hybrid rerank; do
  uv run --extra model evidencerag run --golden $G --config ../configs/$c.yaml --build $B
done
uv run --extra model evidencerag run --golden $G --config ../configs/baseline.yaml --build $S
uv run --extra model evidencerag metrics <RUN_ID> --golden $G   # each run

uv run --extra model python scripts/baseline51/analyze.py \
  --run base=<RUN_ID> --run bm25=<RUN_ID> --run hybrid=<RUN_ID> --run rerank=<RUN_ID> \
  --run structure=<RUN_ID> \
  --compare base=bm25 --compare base=hybrid --compare base=rerank --compare base=structure
```
