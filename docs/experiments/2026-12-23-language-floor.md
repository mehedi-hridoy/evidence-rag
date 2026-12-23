# Analysis plan: language floor on golden B v1 (#210)

Committed on 2026-12-23, before any run with the language floor existed. The design is
[ADR-0048](../adr/0048-language-floor-in-vector-retrieval.md). Results go in a report that links here.

- **Question.** Does the language floor (ADR-0048, `every = 4`) change retrieval on golden B v1?
- **Status of this run.** Implementation check, not confirmation. The idea and the 3-to-1 proportion came from these dev questions. Strict 3:1 interleaving gave 0.8837 against 0.7791 in an earlier check, so a value near 0.88 is expected. A clearly different value is investigated as a bug before anything is reported.
- **Data.** Golden B v1, dev split, 43 answerable of 50. Fixed build `01a2a361-0779-77a9-8395-863b099f3901`. The test split is not run.
- **Runs.** `configs/baseline.yaml` and `configs/language-floor.yaml`, twice each, at one commit. No other value of `every`, no other build.
- **Primary.** Recall@2000, θ = 0.5, all 43 questions, floor minus baseline: paired bootstrap interval and exact McNemar on Hit@B (ADR-0036). An interval that includes zero is "no detectable difference".
- **Secondary.** Hit@B, MRR@10, budgets 500, 1000 and 4000, θ 0.3 and 0.7, budget fill.
- **Cost to same-language questions.** Number of en-en (13) and bn-bn (22) questions with lower Recall@2000. More than one in either cell counts against ever enabling it by default.
- **Cells.** en-bn (6) and bn-en (2) are described with n, not compared (ADR-0044).
- **One-language corpus.** Golden A v1 dev, build `01a29f5b-158c-7e7b-b789-9d9bcafc244b`: the final hits equal the `vector` hits for 35 of 35 questions.
- **Determinism.** Equal `det_hash` for every question in each pair.
- **Also reported.** How many questions had a promotion within the budget, and the search time with and without the floor.
- **What follows.** Whatever the result, `every` is not tuned on dev. The feature stays off by default until one test-split run at a milestone gate (28 answerable, 7 cross-language) shows an interval that excludes zero. With no losses, that needs about four improved questions.
- **Limits to state.** The cross-language items were chosen so that the question-language article lacks the fact, which favours this method. No question uses romanised Bangla.
