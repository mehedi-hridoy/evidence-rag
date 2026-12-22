# ADR-0044: Language and Register Splits in Run Compare Are Exploratory

- **Status:** Accepted (2026-12-19)
- **Date:** 2026-12-19
- **Supersedes:** ADR-0040 §11, for run comparison only (what a split cell may claim and when it is compared). The cell definitions in §11 (query language x evidence language, register) stand.

## Context

ADR-0040 §11 says every language/register cell reports its n and that small cells are "no detectable difference" unless the interval excludes zero. #160 adds the paired comparison (ADR-0036: percentile bootstrap interval, exact McNemar on Hit@B) per cell to `GET /comparisons`. Golden set B has a few dozen questions, so cells have single-digit to low-double-digit questions, and a report shows up to 9 cells (4 pairs, 3 registers, 2 query languages) next to the overall comparison.

## Decision

1. **Per-cell verdicts are exploratory.** No multiplicity correction is applied across cells. The overall comparison is the only claim a report may make; a cell verdict is a lead to investigate. The API marks this with `splits.inference = "exploratory"`.
2. **Floor of 10 paired questions per cell (`MIN_CELL_N`).** A cell with fewer is not compared: it reports `n`, both means, `status: "skipped"` and `reason: "too_few_questions"`. Reasons: with few questions the bootstrap interval collapses (2 questions that both win give an interval of exactly [1, 1], a "significant" verdict from two data points), and exact McNemar over m discordant pairs has p = 2^(1-m) at best (all discordant pairs on one side), which cannot go below 0.05 until m >= 6. Ten keeps the interval from collapsing on a handful of ties or wins and leaves McNemar a chance to report something when most pairs are discordant. The floor is a constant, returned as `min_n`.
3. **Cell membership comes from run A.** A cell holds the paired questions (valid on the chosen metric in both runs) whose frozen labels in run A put them there. Runs of the same dataset, version and split share one golden file, so labels agree; `splits.strata_mismatch` counts paired questions whose labels differ between A and B (or are missing in B) so a disagreement is visible. `splits` is null when either run has no strata.

## Consequences

- Reports must show the cell n and the exploratory marker with every per-cell verdict; the web UI (#159) reads `inference` and `min_n`.
- Raising or lowering the floor is a one-line change here and in `services/compare.py`; the supersession above is the only edit to ADR-0040 (its Status line).
- If cell counts grow (larger golden sets), a multiplicity correction can be added by a new ADR superseding point 1.
