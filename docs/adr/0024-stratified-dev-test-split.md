# ADR-0024: Stratified Dev/Test Split by Hash Rank on Question ID

- **Status:** Accepted
- **Date:** 2026-12-02

## Context

PRD EVAL-3 requires a 60/40 dev/test split, "assigned by a hash of the question ID and stratified by type". The split must be identical across runs and machines (ADR-009), and results are reported by type (EVAL-2). Per-type counts are small: Corpus A has 60 questions, of which at least 9 are unanswerable. EVAL-4 makes every edit to a golden set a new version, and runs record both the version and the split.

## Options considered

- **Per-question hash threshold, type in the key** (`sha256(salt|type|id) < 0.6`): each assignment depends only on its own question, so adding a question never moves another. However, the ratio is 60/40 only in expectation. With 9 unanswerable questions, test gets at most 1 of them about 7% of the time, and the frozen salt makes that permanent. Also, relabelling a question's type moves it between splits, which can leak a tuned-on dev question into test.
- **Per-question hash threshold, ID only:** this is stable under type edits, but it has the same in-expectation-only ratio, so it is not stratified.
- **Seeded random shuffle within each type:** this gives exact ratios. However, the result depends on the input order and on the RNG implementation, and adding one question reshuffles the whole type.
- **Rank by hash of the ID within each type:** this gives exact per-type ratios that do not depend on input order. Adding a question can move one existing question across the boundary.

## Decision

Use **rank by hash of the ID within each type**.

1. The key is `u(id) = int(sha256("evidencerag-split-v1|<id>")[:8 bytes], big-endian) / 2**64`. The type is not part of the key.
2. Within each type, sort the questions by `(u(id), id)`. The first `k = (6*n + 5) // 10` questions are dev and the rest are test, where `n` is the number of questions of that type. This is round-half-up of 0.6·n in integer arithmetic.
3. Duplicate question IDs are an error.
4. The salt, the 0.6 fraction and the rounding rule are part of the golden version. Changing any of them requires a version bump.
5. The implementation is `core/evaluation/split.py`, which provides `assign_splits` and `split_report` (#17).

## Consequences (trade-offs accepted)

- Every type gets an exact 60/40 split. For example, 9 unanswerable questions always split 5 dev / 4 test, so per-type results on test are meaningful.
- Relabelling a question's type counts as removing it from one type and adding it to another. Besides the question itself, it can move at most one boundary question in its old type and one in its new type. Other types are not affected.
- The split becomes a function of the whole golden version, not of each question alone. Adding or removing one question moves at most one existing question per type, the one at the dev/test boundary. This is acceptable because EVAL-4 already treats any edit as a new version, runs record the version and split, and the set is frozen at each gate. Within a version, the split never changes.
- A dev question that moves to test in a later version is a small, bounded leak. Gate reports should use a version that was frozen before tuning on it.

## Revisit if

- The golden set grows continuously (for example through frequent WB-5 promotions), so that boundary flips across versions add up. If that happens, record the split in the golden file at authoring time.
- Per-type counts become large enough (roughly 100 or more) that a per-question threshold would be within a few percent of 60/40.
