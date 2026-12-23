# Retrieval on corpus B (English and Bangla): baseline and paired comparisons (#206)

## Analysis plan (committed before any run)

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
