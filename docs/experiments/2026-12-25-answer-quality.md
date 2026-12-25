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
