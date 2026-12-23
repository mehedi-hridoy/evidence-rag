# Retrieval on corpus B (English and Bangla): baseline and paired comparisons (#206)

**Result.** On golden B v1, dev split, the vector baseline (e5-small, fixed 256-token chunks) has
**Recall@2000 = 0.7791** (θ = 0.5, n = 43 answerable). On the same metric:

- **BM25** (0.5000), and **vector + rerank** with the pinned English cross-encoder (0.4651), are
  worse than the baseline.
- **Hybrid RRF** (0.6977) shows no detectable difference.
- **Structure chunks** (0.8721) are better by the pre-set interval rule, but narrowly: the result
  rests on 4 questions, McNemar gives p = 0.125, and the gain is gone at B = 4000. **It is mostly
  an effect of where the budget ends** (checked after the results): with 48 more tokens,
  B = 2,048, the difference is +0.0233 [+0.0000, +0.0698] (McNemar p = 1.0), no detectable
  difference.

No multiplicity correction was applied to the four comparisons. As a check made after the results,
a Bonferroni correction over the four would leave BM25 and rerank below 0.05 on McNemar, and the
structure interval would include zero. The golden set is agent-curated
and no human has reviewed it.

## Analysis plan (committed before any run)

Committed as `0fd5199`, before the first run.

- Data: `golden/bangladesh-wiki/v1.jsonl`, dev split only (ADR-0024): 50 questions, of which 43
  are answerable and 7 unanswerable. The test split is not run.
- **Primary metric: Recall@B at B = 2000 and θ = 0.5, over all answerable dev questions** (as in
  #51). Everything else (Hit@B, MRR@10, other budgets and θ, question types, language and
  register cells) is secondary or exploratory.
- Comparisons against the vector baseline (`configs/baseline.yaml`, fixed 256-token chunks):
  BM25, hybrid RRF, rerank, and the baseline config on structure chunks. Paired percentile
  bootstrap (10,000 resamples, seed 0) and exact McNemar on Hit@B (ADR-0036). An interval that
  includes zero is reported as "no detectable difference" (EVAL-12). No multiplicity correction.
- Language (question to evidence) and register cells are exploratory (ADR-0044); a cell with
  fewer than 10 paired questions is described, not compared. No conclusion about dialect.

## Setup

| Item | Value |
|---|---|
| Code commit of all runs | `0fd51995484bd31c140692151d033d063d9bd4e2` (reachable through `refs/pull/207/head`; squash merge drops it from `dev`) |
| Corpus | `corpus/bangladesh-wiki` (`docs/corpus/bangladesh-wiki.md`): 60 documents, 30 English, 30 Bangla |
| Collection | `exp-bangladesh-wiki-v1`, `01a2a361-01fb-749c-b51a-a3953ea3a20e` |
| Golden | `golden/bangladesh-wiki/v1.jsonl`, sha256 `d57657b575230d719f4502d6beeb2c788a8b804749abd571e2389631a87e6f02` |
| Split | dev only. n = 50: 43 answerable, 7 unanswerable (excluded from every retrieval metric) |
| Fixed build | `01a2a361-0779-77a9-8395-863b099f3901`: `fixed-2`, 256 tokens, overlap 32, 1,995 chunks |
| Structure build | `01a2a361-075f-7642-ada4-be9a7abc3851`: `structure-2`, 256 tokens, overlap 32, 2,385 chunks |
| Embedder | `intfloat/multilingual-e5-small`, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| Reranker | `cross-encoder/ms-marco-MiniLM-L6-v2`, revision `233902d25c440f23af6f7d6e94d2946bac0bee0a`, top 20 (ADR-0038) |
| Environment | Python 3.12.12, numpy 2.5.5, torch 2.15.0+cpu, psycopg 3.3.6, PostgreSQL 18.2, BM25 tokenizer version 2 |

The shared database server was still PostgreSQL 18.2, although the repository image is now 18.7
(#204). No LLM was called.

## Baseline

### By token budget (θ = 0.5, n = 43; budget fill n = 50)

| Budget B | Recall@B | Hit@B | Budget fill (n = 50) |
|---|---|---|---|
| 500 | 0.4186 | 0.4651 | 0.5524 |
| 1000 | 0.6163 | 0.6279 | 0.7893 |
| 2000 | 0.7791 | 0.7907 | 0.9099 |
| 4000 | 0.8953 | 0.9070 | 0.9653 |

MRR@10 = 0.5764 (it does not depend on the budget).

### Sensitivity to the coverage threshold θ

Cells are Recall@B / Hit@B, n = 43.

| θ | B = 500 | B = 1000 | B = 2000 | B = 4000 | MRR@10 |
|---|---|---|---|---|---|
| 0.3 | 0.4186 / 0.4651 | 0.6163 / 0.6279 | 0.7791 / 0.7907 | 0.8953 / 0.9070 | 0.5764 |
| 0.5 | 0.4186 / 0.4651 | 0.6163 / 0.6279 | 0.7791 / 0.7907 | 0.8953 / 0.9070 | 0.5764 |
| 0.7 | 0.4186 / 0.4651 | 0.6163 / 0.6279 | 0.7791 / 0.7907 | 0.8953 / 0.9070 | 0.5764 |

The baseline numbers are the same at θ = 0.3, 0.5 and 0.7.

### By question type (B = 2000, θ = 0.5)

| Type | n | Recall@B | Hit@B | MRR@10 |
|---|---|---|---|---|
| condition | 4 | 1.0000 | 1.0000 | 0.8750 |
| direct | 35 | 0.7429 | 0.7429 | 0.5167 |
| multi_passage | 4 | 0.8750 | 1.0000 | 0.8000 |
| unanswerable | 7 | n/a | n/a | n/a |

The condition and multi_passage groups have 4 questions each; they support no claim.

## Comparisons

All tables are paired, θ = 0.5, n = 43, candidate minus baseline. No pair was refused and no
question was excluded. **Four comparisons share one baseline and no multiplicity correction was
applied**; the other metrics and budgets add more looks.

A check made after the results: with Bonferroni over the four comparisons, BM25 and rerank stay
below 0.05 on McNemar (4 x 0.0018 = 0.007 and 4 x 0.0023 = 0.009). The structure result does not
survive: the chance of a resample with no win, 0.015, is above the corrected tail of 0.00625.

### Primary: Recall@2000

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.7791 | 0.5000 | -0.2791 [-0.4302, -0.1395] | 1/14/28 | 13/1, p=0.0018 | baseline better |
| Hybrid RRF | 0.7791 | 0.6977 | -0.0814 [-0.1860, +0.0116] | 1/5/37 | 4/1, p=0.3750 | no detectable difference |
| Vector + rerank | 0.7791 | 0.4651 | -0.3140 [-0.4767, -0.1512] | 2/16/25 | 15/2, p=0.0023 | baseline better |
| Structure chunks (vector) | 0.7791 | 0.8721 | +0.0930 [+0.0233, +0.1860] | 4/0/39 | 0/4, p=0.1250 | candidate better |

### Secondary: Hit@2000

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.7907 | 0.5116 | -0.2791 [-0.4186, -0.1395] | 1/13/29 | 13/1, p=0.0018 | baseline better |
| Hybrid RRF | 0.7907 | 0.7209 | -0.0698 [-0.1628, +0.0233] | 1/4/38 | 4/1, p=0.3750 | no detectable difference |
| Vector + rerank | 0.7907 | 0.4884 | -0.3023 [-0.4651, -0.1395] | 2/15/26 | 15/2, p=0.0023 | baseline better |
| Structure chunks (vector) | 0.7907 | 0.8837 | +0.0930 [+0.0233, +0.1860] | 4/0/39 | 0/4, p=0.1250 | candidate better |

### Secondary: MRR@10

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | Verdict |
|---|---|---|---|---|---|
| BM25 | 0.5764 | 0.4645 | -0.1119 [-0.2390, +0.0167] | 7/17/19 | no detectable difference |
| Hybrid RRF | 0.5764 | 0.5544 | -0.0221 [-0.1142, +0.0740] | 8/13/22 | no detectable difference |
| Vector + rerank | 0.5764 | 0.4026 | -0.1738 [-0.3351, -0.0087] | 9/21/13 | baseline better |
| Structure chunks (vector) | 0.5764 | 0.5923 | +0.0159 [-0.0678, +0.1052] | 13/7/23 | no detectable difference |

### Reading each comparison

- **BM25: worse.** It wins on one question (`gb-056`) and loses on 14.
- **Hybrid RRF: no detectable difference** at B = 2000 (one question up, five down). This does not
  show the two are equivalent. At B = 4000 it is worse than the baseline (exploratory).
- **Vector + rerank: worse** on all three metrics (#208 is the follow-up). It wins on two questions and loses on 16, 14 of
  them asked in Bangla.
- **Structure chunks: better** on Recall@2000 and Hit@2000, not on MRR@10. The four wins are
  `gb-014`, `gb-028`, `gb-056` and `gb-087`, and there is no loss. Read it with care:
  - With 4 wins and no loss, the chance that a resample contains none of them is (39/43)^43,
    about 0.015, just under the 0.025 tail. With 3 wins the interval would reach zero.
  - Exact McNemar on the same four questions gives p = 0.125.
  - In all four the baseline had the evidence, at rank 8 or 12, outside the 2,000 tokens (see the
    failure analysis). At B = 4000 the two configurations have equal Recall (one win, one loss).
  - For three of the four (`gb-028`, `gb-056`, `gb-087`) the baseline's evidence ends at token
    2,048: eight chunks of 256 tokens, 48 more than the budget. See the next section.
  - Structure chunks are also smaller (about 200 tokens against 252, see Budget fill), so this
    comparison cannot tell the effect of structure from the effect of chunk size. #209 is the
    follow-up, with size-matched chunks.

### The budget edge (post hoc)

B = 2,048 is not in the plan or the stored metric grid. It was chosen after seeing the misses,
and is computed from the stored rankings with the same statistics (θ = 0.5, n = 43). It does not
replace the primary result.

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.8488 | 0.5233 | -0.3256 [-0.4651, -0.1860] | 0/15/28 | 14/0, p=0.0001 | baseline better |
| Hybrid RRF | 0.8488 | 0.6977 | -0.1512 [-0.2558, -0.0581] | 0/7/36 | 6/0, p=0.0313 | baseline better |
| Vector + rerank | 0.8488 | 0.4651 | -0.3837 [-0.5349, -0.2442] | 0/17/26 | 16/0, p<0.0001 | baseline better |
| Structure chunks (vector) | 0.8488 | 0.8721 | +0.0233 [+0.0000, +0.0698] | 1/0/42 | 0/1, p=1.0000 | no detectable difference |

The BM25 and rerank verdicts do not depend on these 48 tokens. The structure and hybrid verdicts
do: hybrid's "no detectable difference" at 2,000 becomes "baseline better" at 2,048. Eight
baseline chunks fit at 2,048 and seven at 2,000, so small changes of budget move the baseline in
steps.

### Recall at other budgets (exploratory)

B = 500:

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.4186 | 0.4070 | -0.0116 [-0.1512, +0.1395] | 5/6/32 | 6/5, p=1.0000 | no detectable difference |
| Hybrid RRF | 0.4186 | 0.4535 | +0.0349 [-0.0698, +0.1512] | 4/3/36 | 3/4, p=1.0000 | no detectable difference |
| Vector + rerank | 0.4186 | 0.3023 | -0.1163 [-0.3023, +0.0698] | 7/12/24 | 12/7, p=0.3593 | no detectable difference |
| Structure chunks (vector) | 0.4186 | 0.5349 | +0.1163 [+0.0000, +0.2442] | 8/2/33 | 2/6, p=0.2891 | no detectable difference |

B = 1000:

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.6163 | 0.4419 | -0.1744 [-0.3140, -0.0349] | 2/10/31 | 10/2, p=0.0386 | baseline better |
| Hybrid RRF | 0.6163 | 0.5814 | -0.0349 [-0.1744, +0.1047] | 5/6/32 | 6/5, p=1.0000 | no detectable difference |
| Vector + rerank | 0.6163 | 0.4070 | -0.2093 [-0.3953, -0.0116] | 6/15/22 | 14/6, p=0.1153 | baseline better |
| Structure chunks (vector) | 0.6163 | 0.6977 | +0.0814 [+0.0116, +0.1628] | 4/0/39 | 0/4, p=0.1250 | candidate better |

B = 4000:

| Candidate | Baseline | Candidate value | Difference [95% CI] | W/L/T | McNemar on Hit@B: only baseline / only candidate | Verdict |
|---|---|---|---|---|---|---|
| BM25 | 0.8953 | 0.6047 | -0.2907 [-0.4302, -0.1628] | 0/13/30 | 12/0, p=0.0005 | baseline better |
| Hybrid RRF | 0.8953 | 0.7791 | -0.1163 [-0.2093, -0.0233] | 0/5/38 | 5/0, p=0.0625 | baseline better |
| Vector + rerank | 0.8953 | 0.7791 | -0.1163 [-0.2093, -0.0233] | 0/5/38 | 5/0, p=0.0625 | baseline better |
| Structure chunks (vector) | 0.8953 | 0.8953 | +0.0000 [-0.0698, +0.0698] | 1/1/41 | 1/1, p=1.0000 | no detectable difference |

### All configurations (Recall@B at θ = 0.5, n = 43)

| Configuration | B = 500 | B = 1000 | B = 2000 | B = 4000 | MRR@10 |
|---|---|---|---|---|---|
| Baseline (vector) | 0.4186 | 0.6163 | 0.7791 | 0.8953 | 0.5764 |
| BM25 | 0.4070 | 0.4419 | 0.5000 | 0.6047 | 0.4645 |
| Hybrid RRF | 0.4535 | 0.5814 | 0.6977 | 0.7791 | 0.5544 |
| Vector + rerank | 0.3023 | 0.4070 | 0.4651 | 0.7791 | 0.4026 |
| Structure chunks (vector) | 0.5349 | 0.6977 | 0.8721 | 0.8953 | 0.5923 |

### Sensitivity

The script computed 144 comparisons (3 metrics, 4 budgets, 3 θ values, 4 candidates): 81 "no
detectable difference", 51 "baseline better", 12 "candidate better". These are not independent
tests. No verdict changes with θ. The only values that move with θ are the rerank run's (for
example Recall@2000 is 0.4884 at θ = 0.3 and 0.4651 at θ = 0.5 and 0.7).

### Budget fill (n = 50)

| Configuration | B = 500 | B = 1000 | B = 2000 | B = 4000 |
|---|---|---|---|---|
| Baseline (vector) | 0.5524 | 0.7893 | 0.9099 | 0.9653 |
| BM25 | 0.5607 | 0.7838 | 0.9069 | 0.9627 |
| Hybrid RRF | 0.5512 | 0.7861 | 0.9070 | 0.9649 |
| Vector + rerank | 0.5558 | 0.7910 | 0.9095 | 0.9644 |
| Structure chunks (vector) | 0.7209 | 0.8691 | 0.9406 | 0.9699 |

Structure chunks are smaller (mean 205.6 tokens in Bangla and 199.3 in English, against 252.5
and 251.9), so more fit: 8.6 chunks on average within 2,000 tokens against 7.2, over the 43
answerable questions. At B = 500 the structure run also uses much more of the budget.

## Language and register cells (exploratory, ADR-0044)

A cell is question language to evidence language, from the project's splits. `gb-016` has
evidence in both languages and is counted in en-bn. Recall@2000, θ = 0.5; n is the answerable
questions in the cell. **Cells with n < 10 are descriptive only.** For dialect only n is given:
the wording has had no native-speaker review.

| Cell | n | Baseline (vector) | BM25 | Hybrid RRF | Vector + rerank | Structure chunks (vector) |
|---|---|---|---|---|---|---|
| en-en | 13 | 1.0000 | 0.8077 | 0.9615 | 0.8846 | 1.0000 |
| en-bn | 6 | 0.0833 | 0.0000 | 0.0833 | 0.0833 | 0.2500 |
| bn-en | 2 | 0.5000 | 0.0000 | 0.0000 | 0.0000 | 0.5000 |
| bn-bn | 22 | 0.8636 | 0.5000 | 0.7727 | 0.3636 | 1.0000 |

| Cell | n | Baseline (vector) | BM25 | Hybrid RRF | Vector + rerank | Structure chunks (vector) |
|---|---|---|---|---|---|---|
| standard | 38 | 0.7500 | 0.5658 | 0.6842 | 0.4474 | 0.8553 |
| colloquial | 3 | 1.0000 | 0.0000 | 1.0000 | 0.6667 | 1.0000 |
| dialect | 2 | - | - | - | - | - |

| Cell | n | Baseline (vector) | BM25 | Hybrid RRF | Vector + rerank | Structure chunks (vector) |
|---|---|---|---|---|---|---|
| en | 19 | 0.7105 | 0.5526 | 0.6842 | 0.6316 | 0.7632 |
| bn | 24 | 0.8333 | 0.4583 | 0.7083 | 0.3333 | 0.9583 |

Cells with at least 10 questions, paired against the baseline on Recall@2000. These verdicts are
leads, not claims:

| Cell | n | Candidate | Difference [95% CI] | W/L/T | McNemar only baseline / only candidate | Exploratory verdict |
|---|---|---|---|---|---|---|
| en-en | 13 | BM25 | -0.1923 [-0.4231, +0.0000] | 0/3/10 | 2/0, p=0.5000 | no detectable difference |
| en-en | 13 | Hybrid RRF | -0.0385 [-0.1154, +0.0000] | 0/1/12 | 0/0, p=1.0000 | no detectable difference |
| en-en | 13 | Vector + rerank | -0.1154 [-0.3077, +0.0000] | 0/2/11 | 1/0, p=1.0000 | no detectable difference |
| en-en | 13 | Structure chunks (vector) | +0.0000 [+0.0000, +0.0000] | 0/0/13 | 0/0, p=1.0000 | no detectable difference |
| bn-bn | 22 | BM25 | -0.3636 [-0.5909, -0.1364] | 1/9/12 | 9/1, p=0.0215 | baseline better |
| bn-bn | 22 | Hybrid RRF | -0.0909 [-0.2727, +0.0909] | 1/3/18 | 3/1, p=0.6250 | no detectable difference |
| bn-bn | 22 | Vector + rerank | -0.5000 [-0.7727, -0.2273] | 2/13/7 | 13/2, p=0.0074 | baseline better |
| bn-bn | 22 | Structure chunks (vector) | +0.1364 [+0.0000, +0.3182] | 3/0/19 | 0/3, p=0.2500 | no detectable difference |
| question en | 19 | BM25 | -0.1579 [-0.3158, -0.0263] | 0/4/15 | 3/0, p=0.2500 | baseline better |
| question en | 19 | Hybrid RRF | -0.0263 [-0.0789, +0.0000] | 0/1/18 | 0/0, p=1.0000 | no detectable difference |
| question en | 19 | Vector + rerank | -0.0789 [-0.2105, +0.0000] | 0/2/17 | 1/0, p=1.0000 | no detectable difference |
| question en | 19 | Structure chunks (vector) | +0.0526 [+0.0000, +0.1579] | 1/0/18 | 0/1, p=1.0000 | no detectable difference |
| question bn | 24 | BM25 | -0.3750 [-0.5833, -0.1667] | 1/10/13 | 10/1, p=0.0117 | baseline better |
| question bn | 24 | Hybrid RRF | -0.1250 [-0.2917, +0.0417] | 1/4/19 | 4/1, p=0.3750 | no detectable difference |
| question bn | 24 | Vector + rerank | -0.5000 [-0.7500, -0.2500] | 2/14/8 | 14/2, p=0.0042 | baseline better |
| question bn | 24 | Structure chunks (vector) | +0.1250 [+0.0000, +0.2500] | 3/0/21 | 0/3, p=0.2500 | no detectable difference |
| standard | 38 | BM25 | -0.1842 [-0.3289, -0.0526] | 1/9/28 | 8/1, p=0.0391 | baseline better |
| standard | 38 | Hybrid RRF | -0.0658 [-0.1711, +0.0395] | 1/4/33 | 3/1, p=0.6250 | no detectable difference |
| standard | 38 | Vector + rerank | -0.3026 [-0.4737, -0.1316] | 2/14/22 | 13/2, p=0.0074 | baseline better |
| standard | 38 | Structure chunks (vector) | +0.1053 [+0.0263, +0.2105] | 4/0/34 | 0/4, p=0.1250 | candidate better |

The register split mixes both languages, and the cross-language cells (en-bn 6, bn-en 2) are too
small to compare. Variant groups share evidence (`golden/bangladesh-wiki/README.md`), so some
questions are correlated and the intervals treat them as independent.

## Bias check (ADR-0023 rule 8, ADR-0043)

ADR-0043 splits by `edited`; every record here has `edited: false`, so that split is a single
group. The split below is by `paraphrased`, as question language and evidence language allow.
Overlap is the share of the question's distinct tokens (BM25 tokenizer, `english` stop list, no
stemming) that occur in its evidence quotes. The last five columns are Hit@2000.

| Question language | Evidence | Paraphrased | n | Mean overlap | Baseline (vector) | BM25 | Hybrid RRF | Vector + rerank | Structure chunks (vector) |
|---|---|---|---|---|---|---|---|---|---|
| bn | other language | no | 2 | 0.0000 | 1/2 | 0/2 | 0/2 | 0/2 | 1/2 |
| bn | same language | no | 12 | 0.3413 | 11/12 | 7/12 | 10/12 | 4/12 | 12/12 |
| bn | same language | yes | 10 | 0.1712 | 8/10 | 4/10 | 7/10 | 4/10 | 10/10 |
| en | other language | no | 6 | 0.0500 | 1/6 | 0/6 | 1/6 | 1/6 | 2/6 |
| en | same language | no | 10 | 0.4620 | 10/10 | 9/10 | 10/10 | 10/10 | 10/10 |
| en | same language | yes | 3 | 0.1333 | 3/3 | 2/3 | 3/3 | 2/3 | 3/3 |

- `gb-016` has evidence in both languages. It is counted in the "other language" row for English.
- Paraphrased questions share fewer words with their evidence than the others, in both languages.
- The stop list is English only, so overlap is not comparable between English and Bangla.
- Cross-language overlap is near zero by construction. All paraphrases are same-language.
- Hit rates differ by a few questions between the paraphrased and other groups (for Bangla BM25,
  7/12 against 4/10). The groups are too small to read this as an effect, and no interval was
  computed for it.
- The paraphrases were written by the model that drafted the questions and had seen the evidence.
  There are no human-written questions to compare with.

## Failure analysis: the 10 questions the baseline misses at B = 2000

Each row is what the stored trace shows. "Rank" is the first rank at which at least half of the
evidence sentence is covered; "tokens" is the chunk tokens up to that rank.

| Question | Cell | Evidence in the baseline ranking | What the trace shows | Structure run |
|---|---|---|---|---|
| `gb-013` Sundarbans World Heritage year | en-bn | not in top 20 | all 20 hits are English chunks, led by `en/sundarbans.md` | missed |
| `gb-060` first woman student, Dhaka University | en-bn | not in top 20 | all 20 hits are English chunks, led by `en/university-of-dhaka.md` | missed |
| `gb-061` year exports stopped | en-bn | not in top 20 | all 20 hits are English chunks; the question does not name jamdani, and the top hit is `en/ilish.md` | missed |
| `gb-098` visitor seats, parliament building | en-bn | not in top 20 | all 20 hits are English chunks, led by `en/jatiya-sangsad.md` | rank 13, 2,578 tokens |
| `gb-014` other name of the Padma | en-bn | rank 12, 2,939 tokens | 2 of the 20 hits are Bangla; the English chunks rank above | hit at rank 9, 1,519 tokens |
| `gb-016` Dhaka metro population, both articles | en-bn (both) | English span rank 1; Bangla span not in top 20 | all 20 hits are English, so Recall is 0.5 | missed (Bangla span) |
| `gb-066` storm surge height, Bhola cyclone | bn-en | rank 9, 2,304 tokens | 19 of the 20 hits are Bangla | missed |
| `gb-028` year of return to parliamentary democracy | bn-bn | rank 8, 2,048 tokens | 7 chunks fit; the 8th ends at 2,048 | hit at rank 7, 1,567 tokens |
| `gb-056` goods exported through Chittagong port | bn-bn | rank 8, 2,048 tokens | same as above | hit at rank 5, 1,280 tokens |
| `gb-087` area of the Dhaka University campus | bn-bn | rank 8, 2,048 tokens | same as above | hit at rank 5, 1,280 tokens |

So the misses are of two visible kinds: the evidence is in the other language and ranks low or not
at all (7 rows), or it is in the same language and falls one chunk past the budget (3 rows).
Across all answerable questions, the baseline's top 20 are in the question's language in 98.7% of
hits for English questions (n = 19) and 94.4% for Bangla questions (n = 24). The corpus has both
languages' articles on the same topics, and the golden cross-language items were chosen so that
the question's own language article does not hold the fact. These traces do not show why the
embedder ranks that way.

Follow-ups: #210 (cross-language retrieval) for the first kind, and #209 (chunker default) for the
budget edge and the structure result.

`gb-061` depends on context the question does not give ("exports" of what). It should be on the
list for a human review of the golden set.

## Things to know when reading the numbers

**The reranker is an English model.** `ms-marco-MiniLM-L6-v2` is pinned by ADR-0038. In these runs:

- Its tokenizer splits Bangla words into single characters or `[UNK]`.
- 407 of the 473 (Bangla question, Bangla chunk) pairs, and 8 of the 11 (English, Bangla) pairs,
  are longer than its 512-token input, so the end of the chunk is cut off. No English-chunk pair
  is.
- Of the 14 Bangla questions it lost, 13 have Bangla evidence. In 8 of those the vector ranking
  had the evidence at rank 1, and reranking moved it to rank 10 or lower.
- In every lost question but one, the reranker could read the whole evidence sentence in an
  evidence chunk. The exception is `gb-053`, where the cut removes the last 16 of the sentence's
  271 characters (94% visible, far above the θ = 0.5 threshold). **So truncating the evidence did
  not cause these losses.** The traces show that the model scored other chunks higher; they do not
  show why. Its tokenization of Bangla and the truncation of competing chunks are possible factors
  that were not tested.
- It also lost two English questions with English evidence (`gb-006`, half of `gb-009`).
- ADR-0038 says to revisit the choice when a non-English corpus is added (`bge-reranker-v2-m3`).
  That condition now applies. It also names a p95 above 2 s on the deploy VM; the median here was
  2.9 s, but on a desktop, so that condition has not been measured. #208 is the follow-up (skip
  reranking for Bangla queries or chunks).

**BM25 cannot match across languages** except on shared tokens such as digits or names. All its
hits are in the question's language, and it finds no evidence within 2,000 tokens in the 8 cross-language questions.
That is not the whole gap: in bn-bn it has 0.5000 against 0.8636. The traces were not examined
for why; the tokenizer does no stemming, which is a candidate and was not tested.

**Bangla uses more of the token budget per character.** The fixed build's chunks average 252.5
tokens and 812 characters in Bangla, against 251.9 tokens and 1,068 characters in English. So an
equal token budget holds less Bangla text. These runs do not isolate the effect of that.

## Determinism (EVAL-13)

Each configuration ran twice in separate processes, compared per question on `det_hash` and on the
stored stages without timing keys.

| Pair | Runs | Identical `det_hash` | Identical stages |
|---|---|---|---|
| Baseline | `01a2a367-ff96-74c5-ba7c-922f308a3b34`, `01a2a368-33c4-73b0-8cc2-b103ee623657` | 50/50 | 50/50 |
| BM25 | `01a2a368-3943-7d58-88f3-a9a6a25b3e7b`, `01a2a368-3eba-75fb-9819-97ff1f43228c` | 50/50 | 50/50 |
| Hybrid RRF | `01a2a368-4435-7741-8157-fe3f6526265e`, `01a2a368-4bd8-7acf-afbb-b765be59090e` | 50/50 | 50/50 |
| Vector + rerank | `01a2a368-6961-70aa-a1b7-edcf7f91c3e8`, `01a2a36a-6112-7577-8e6d-fc68ff3fb637` | 50/50 | 50/50 |
| Structure chunks | `01a2a368-5390-7759-a3e8-1ac50646a307`, `01a2a368-5963-7c99-8545-6380a2884e91` | 50/50 | 50/50 |

QA re-ran the baseline (`01a2a371-ad93-7381-bf07-cd15055d5765`) and BM25
(`01a2a371-b258-70c7-a5c6-53d000dbcdb6`) at `88d3313` and reported identical `det_hash` (50/50
each) and metric values (PR #207).

The first run of each pair is the one reported. All 50 query embeddings were computed again with
the model and were bit-identical to the cached ones the runs read. Index builds were not rebuilt,
and no interrupted-and-resumed run was made here. Everything ran on one machine.

| Configuration | Config hash |
|---|---|
| Baseline and structure | `3938799c2966eaddfd64af247bf568cff5bc8a4e2f2bce36a072ff1866742d9f` |
| BM25 | `41ced6e22094d2748536d75b6e393b07572410a590e3277c82254ba25972518d` |
| Hybrid RRF | `98c40be2423e2d67ab9bb6cd4d7c61dac92b0e985fd367535fcc2336f5fac209` |
| Vector + rerank | `26dcba12e9ca33029ef234166473ad6de6303a13746d6d094c639ac28ce9bc49` |

## Timings

Machine: 11th Gen Intel Core i5-1135G7, 8 threads, 23 GB RAM, CPU only, a desktop in use (browser
and a virtual machine running). Treat all timings as indicative. The 1-minute load average was
about 3.3 when the reranker runs began and 7.3 when they ended.

| Step | Time |
|---|---|
| Fixed build, 1,995 chunks (the two builds ran side by side) | 405 s |
| Structure build, 2,385 chunks | 395 s |
| Vector query, first run, median / max (n = 50) | 37 ms / 9.4 s (the max includes loading the model) |
| Vector query, repeat run with cached embeddings, median / max | 8.1 ms / 10.9 ms |
| BM25 query, median / max | 1.0 ms / 2.2 ms |
| Rerank of 20 candidates, median / max, two runs | 2.93 s / 6.5 s and 2.98 s / 8.7 s |
| Whole run of 50 questions: vector, BM25 or hybrid with cached embeddings | under 2 s |
| Whole run: vector + rerank, two runs | 129 s and 159 s |

## Compared with the FastAPI result (#51)

| Configuration | FastAPI Recall@2000 (n = 29) | Corpus B Recall@2000 (n = 43) |
|---|---|---|
| Baseline | 0.9828 | 0.7791 |
| BM25 | 0.8966, no detectable difference | 0.5000, worse |
| Hybrid RRF | 0.9655, no detectable difference | 0.6977, no detectable difference |
| Vector + rerank | 0.9828, no detectable difference | 0.4651, worse |
| Structure chunks | 0.9655, no detectable difference | 0.8721, better (narrowly) |

The two sets differ in corpus, language, questions, curation and n, so no difference between the
columns is tested, and none can be attributed to language alone. What can be said: this baseline
is not at the ceiling, so this set has room to show improvements that the FastAPI set did not. On
the 13 en-en questions here the baseline has Recall@2000 1.0000; the lower overall figure comes
from the other cells.

## Limits

- n = 43; one question is about 2.3 points. Cells are much smaller.
- Golden B v1 is agent-curated: no human wrote, rewrote or verified any question or answer, and
  the same model picked the evidence and wrote the questions.
- The dialect items need review by a native speaker.
- Variant groups share evidence, so their scores are correlated.
- Evidence is one whole sentence; a chunk with the fact but not that sentence does not count.
- Dev split only. One embedder, one reranker, one chunk size, default BM25 and RRF parameters.

## Reproduce

Needs `docker compose up -d db` and the corpus in `corpus/bangladesh-wiki`
(`docs/corpus/bangladesh-wiki.md`). Run from `backend/`. A new database gets new ids. To repeat the
runs, check out the run commit; `analyze.py` needs the commit that added this report.

```bash
export EVIDENCERAG_EMBEDDER=e5
export EVIDENCERAG_DATABASE_URL=postgresql://evidencerag:evidencerag@localhost:5434/evidencerag
uv sync --extra model
uv run --extra model evidencerag migrate
# new database only:
uv run --extra model evidencerag ingest ../corpus/bangladesh-wiki --collection exp-bangladesh-wiki-v1
uv run --extra model python scripts/baseline51/build_indexes.py --collection exp-bangladesh-wiki-v1

G=../golden/bangladesh-wiki/v1.jsonl
B=01a2a361-0779-77a9-8395-863b099f3901   # fixed
S=01a2a361-075f-7642-ada4-be9a7abc3851   # structure
for c in baseline bm25 hybrid rerank; do   # each twice
  uv run --extra model evidencerag run --golden $G --config ../configs/$c.yaml --build $B
done
uv run --extra model evidencerag run --golden $G --config ../configs/baseline.yaml --build $S   # twice
uv run --extra model evidencerag metrics <RUN_ID> --golden $G   # each run

# tables, comparisons, cells, bias check, determinism
uv run --extra model python scripts/baseline51/analyze.py \
  --run base=<ID> --run base2=<ID> --run bm25=<ID> --run bm25b=<ID> --run hybrid=<ID> \
  --run hybridb=<ID> --run rerank=<ID> --run rerankb=<ID> --run structure=<ID> \
  --run structureb=<ID> --identical base=base2 --identical bm25=bm25b \
  --identical hybrid=hybridb --identical rerank=rerankb --identical structure=structureb \
  --compare base=bm25 --compare base=hybrid --compare base=rerank --compare base=structure \
  --bias $G --bias-by paraphrased --check-queries $G
# failure analysis, chunk sizes and reranker input lengths
uv run --extra model python scripts/baseline51/analyze.py \
  --run base=<ID> --run bm25=<ID> --run hybrid=<ID> --run rerank=<ID> --run structure=<ID> --ranks $G \
  --compare base=bm25 --compare base=hybrid --compare base=rerank --compare base=structure \
  --posthoc-budget 2048   # the post hoc budget-edge table
```
