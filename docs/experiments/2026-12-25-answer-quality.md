# Answer quality of the local profile on both dev sets (#238)

## Analysis plan (committed before any run)

**Question:** how often does the app, as it runs on a laptop, answer correctly, stay within its sources, and refuse when it should?

- **Data:** dev splits only (ADR-0024): `golden/fastapi/v1.jsonl` (35 questions, 29 answerable) and `golden/bangladesh-wiki/v1.jsonl` (50 questions, 43 answerable). The test splits are not run. Agents wrote both sets and no human has reviewed them.
- **System:** `configs/answer-local.yaml`, the settings of `deploy/llm/local.env`: Qwen3.5 4B, vector search, 1,000-token budget, 300 output tokens, temperature 0. Single questions without history, so follow-ups are not measured. Fixed-chunk builds `01a29f5b` (FastAPI) and `01a2a361-0779` (corpus B). One run per set.
- **Judge:** `erag-gemma4-e4b-q4km`, a different model family from the generator, rubric version 2 for both rubrics.
- **Primary metric:** share of answerable questions judged fully `correct`, per set, with a 95% Wilson interval. A refusal on an answerable question counts as incorrect. The mean score (correct 1, partial 0.5) is secondary.
- **Secondary:** faithfulness; abstention precision and recall (unanswerable = positive, EVAL-10); share of answers cut off at 300 tokens; claim-check verdicts; correctness per question language on corpus B (descriptive).
- **Is the judge right?** The user labels 50 answers for correctness without seeing the judge's label: 20 from FastAPI and 30 from corpus B, drawn from the answerable questions with seed 0. EVAL-8 asks for 60; 50 was agreed to limit the work. The judge is trusted only if unweighted Cohen's kappa is at least 0.6. If it is not, the user's labels are the result and the judge's numbers are reported as untrusted. Until the labels exist, every judge number is provisional. Faithfulness is not labelled by a human here and stays provisional.
- **Causes:** each answer that is not correct is sorted by whether the gold evidence was in the context (generation error, wrong refusal, bad reference) or not (retrieval miss).
- Failed items are retried once with `--retry-failed` and then reported. No setting, prompt or question changes after seeing the results. A wrong reference found on the way is listed, not fixed, in this report.

## Results

**Every grade below comes from an AI judge and no person has checked it. Treat the numbers as provisional.**

Runs: FastAPI `01a2acb9-b443-7d84-8843-7c0c5c1f5b7b`, corpus B `01a2acc7-352d-7784-bb4e-cd62ad16f907`. One run each, dev splits, no failed items.

| | FastAPI docs | Bangladesh wiki (corpus B) |
|---|---|---|
| **Fully correct (primary)** | **26 of 29, 0.90 [0.74, 0.96]** | **26 of 43, 0.60 [0.46, 0.74]** |
| Partly correct / wrong / refused | 1 / 0 / 2 | 7 / 5 / 5 |
| Mean score | 0.91 | 0.69 |
| Unanswerable questions refused (recall) | 6 of 6 [0.61, 1.00] | 7 of 7 [0.65, 1.00] |
| Refusals that were right (precision) | 6 of 8 [0.41, 0.93] | 7 of 12 [0.32, 0.81] |
| Judged faithful to the passages | 27 of 27 | 35 of 38 |
| Answers cut off at 300 tokens | 0 | 0 |
| Median time to first word / to the end | 16.5 s / 21.0 s | 24.9 s / 29.1 s |

The intervals are 95% Wilson intervals.

### Corpus B by question language (descriptive)

| | Fully correct | Evidence recall at 1,000 tokens |
|---|---|---|
| Bangla | 17 of 24, 0.71 [0.51, 0.85] | 0.71 |
| English | 9 of 19, 0.47 [0.27, 0.68] | 0.50 |

The intervals overlap and the questions differ, so this does not show that the app is better in Bangla. The gap follows the gap in search.

### Why answers were not correct

| Gold evidence in the context | FastAPI: correct / total | Corpus B: correct / total |
|---|---|---|
| All of it | 24 / 25 | 23 / 26 |
| Part of it | 1 / 1 | 0 / 1 |
| None of it | 1 / 3 | 3 / 16 |

"Gold evidence" is the labelled passage. The answer can also stand in another passage, so the passages of every corpus B answer that fell short were read again (by an agent, after the results were known):

| Cause on corpus B | Questions | Count |
|---|---|---|
| Search: the answer was in none of the passages | `gb-013` `gb-014` `gb-026` `gb-056` `gb-060` `gb-061` `gb-066` `gb-087` `gb-098` | 9 |
| Model or grading: the answer was there | `gb-009` `gb-012` `gb-017` `gb-027` `gb-040` `gb-070` `gb-081` | 7 |
| Mixed: one of two needed passages was there | `gb-016` | 1 |

**Search is the largest single cause, but only just over half of the cases.** The model also left out parts of an answer it had (`gb-009`, `gb-027`), and once gave the damage figure of a different storm (`gb-081`). On FastAPI, `fa-004` and `fa-058` were refused without the gold evidence in the context, and `fa-002` was partly correct with all of it.

On the same run, recall rises from 0.62 at 1,000 tokens to 0.78 at 2,000, so a larger budget is one thing to test. It can only help with the search cases, and its price is a longer wait for the first word.

### The claim check disagrees with the judge

| | Supported | Not supported | Wrong passage cited | No citation | All claims |
|---|---|---|---|---|---|
| FastAPI | 21 | 13 | 1 | 20 | 55 |
| Corpus B | 30 | 8 | 1 | 2 | 41 |

A claim without a citation is not checked against a passage, so the FastAPI total misleads: 18 of its 20 uncited claims come from one answer, `fa-002`, mostly lines of a JSON example split as if they were sentences. **Of the 35 FastAPI claims with a citation, the check accepted 21**, while the judge called every one of those answers faithful. At least one of the two is off, and only a human reading would show which.

### Items to look at

Listed, not changed:

- `gb-013` answered "1997" and cited a passage, but no passage it was given contains that year. The answer is not grounded, and both the judge and the claim check flagged it.
- The three answers judged unfaithful are `gb-013`, `gb-029` and `gb-040`.
- `gb-087` gave 275.83 acres for the main campus, with a citation; the reference says 254.08. The sources may disagree.
- `gb-040` and `gb-056` say in their own words that the documents do not mention it, instead of using the refusal phrase. They count as wrong here, not as refusals. In `gb-040` the answer was in the context.

## Deviations from the plan

- **No human labels.** The 50 blind labels were dropped to avoid giving the user that work. Cohen's kappa is therefore unknown, and by the plan's own rule the judge is not yet trusted.
- **Five answers were graded on a second pass.** The judge call failed for 2 FastAPI and 3 corpus B answers (timeout or provider error). The same judge command was run again with the same settings; it graded only those five. All five came back correct.

## Limits

- Small sets, written by agents and not reviewed by a person; one run per set.
- Single questions only. Follow-ups in a conversation are not measured.
- One laptop, one 4B model. Times depend on the machine and leave out the claim check (with it, the median to the end is 22.9 s and 30.1 s).
- Dev splits only. The test splits are still unseen.

## Reproduce

From `backend/`, with the settings of `deploy/llm/local.env`:

```
evidencerag run --answer --golden ../golden/<set>/v1.jsonl --config ../configs/answer-local.yaml --build <BUILD_ID> --split dev
evidencerag judge <RUN_ID> --model erag-gemma4-e4b-q4km --golden ../golden/<set>/v1.jsonl
evidencerag metrics <RUN_ID> --golden ../golden/<set>/v1.jsonl
```
