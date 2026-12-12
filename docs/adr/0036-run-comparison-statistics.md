# ADR-0036: Run comparison: paired bootstrap interval and exact McNemar

- Status: Accepted
- Date: 2026-12-12

## Context
WB-3 and EVAL-11/12: two runs are compared on the same questions with per-question wins, losses
and ties, a 95% paired bootstrap interval (10,000 resamples) on the metric difference and
McNemar's test on Hit@B; a difference whose interval includes zero is "no detectable
difference". With 30-60 questions, the result must be exactly reproducible (same inputs, same
numbers, any machine) and explainable at the phase gate.

## Options considered
1. scipy (`scipy.stats.bootstrap`, `mcnemar` in statsmodels): two heavy dependencies, and the
   statistics are a core learning goal (PRD §3).
2. **Hand-written in `core/evaluation/stats.py`, NumPy only, legacy `RandomState` for resampling.**
3. Pure-Python `random.Random`: stable stream, but ~1M calls per comparison (~0.5 s).

## Decision
Option 2.
- **Pairing:** questions `done` in both runs with a non-null value of the chosen metric
  (unanswerable questions drop out of gold metrics, ADR-0028 §7). `d_i = b_i - a_i` (B minus A,
  so positive means B is better). Runs must share `dataset`, `dataset_version` and `split`;
  build and config may differ (that is the experiment).
- **Bootstrap:** percentile method. `RandomState(seed).randint(0, n, size=(R, n))`, R = 10,000,
  seed = 0, confidence 0.95; resample means via `d[idx].mean(axis=1)`, sorted;
  `j = R * 25 // 1000` (integer arithmetic), `low = means[j]`, `high = means[R - 1 - j]`
  (indices 250 and 9749). No interpolation and no float index, so the definition is exact. `RandomState` is NumPy's frozen legacy stream, so
  numbers do not change across NumPy versions. R and seed are returned with the result.
- **Verdict (EVAL-12):** `low <= 0 <= high` -> `no_detectable_difference`; `low > 0` ->
  `b_better`; `high < 0` -> `a_better`.
- **Wins/losses/ties:** per question, `d > 0` win for B, `d < 0` loss, `d == 0` tie (exact; metric
  values are ratios of small integers).
- **McNemar, exact two-sided:** on Hit@B at the same budget and theta (always, whatever metric is
  chosen for the interval). `b_only` = hit in B only, `a_only` = hit in A only, `m = a_only + b_only`;
  `p = min(1, 2 * sum_{i<=min(a_only,b_only)} C(m, i) / 2^m)`, computed with `math.comb` and
  `fractions.Fraction`; `m = 0` gives `p = 1`. Exact rather than chi-square because `m` is small.
- **Metrics allowed:** `recall_at_budget` (default), `hit_at_budget`, `mrr_at_k`, `budget_fill`,
  with `budget` in {500, 1000, 2000, 4000} and `theta` in {0.3, 0.5, 0.7} (current
  `metric_version` only). Every number carries its `n`.
- **API:** `GET /api/v1/comparisons?a=&b=&metric=&budget=&theta=` (PRD §8 path; not
  `/runs/compare`, which would collide with `/runs/{id}`). Computed on request, not stored:
  it is a pure function of stored metric values. `409 runs_not_comparable`, `422 nothing_to_compare`
  (n = 0), `404 run_not_found`.

## Consequences (trade-offs accepted)
- Percentile bootstrap undercovers slightly at small n; accepted for simplicity (BCa is a revisit).
- `STATS_VERSION = 1` in `stats.py` is returned in the response; a change of method bumps it.
- Comparing runs on different builds is allowed; the UI shows both build ids so it is visible.

## Revisit if
n stays below ~30 (consider BCa or a permutation test), or more than two runs need comparing at
once (then multiple-comparison correction).
