# Gemma 4 E4B JSON validity on the judge and verifier prompts (#141, ADR-0042 follow-up)

ADR-0042 §2 left open: before Gemma E4B is chosen as a judge or verifier, measure its JSON validity on the structured prompts.

## Setup

- Model: `erag-gemma4-e4b-q4km` (Q4_K_M, pin in `deploy/llm/models.lock`) on Ollama 0.40.22, `num_thread=4`, `num_ctx=8192`, temperature 0, seed 42, thinking off (`reasoning_effort: "none"`), `response_format` json_schema (constrained decoding), through `OpenAICompatClient` (`/v1`).
- Inputs: 7 answerable items of `backend/scripts/bakeoff/questions.jsonl` (en-01..en-04, bn-01..bn-03), with the answers of Qwen3.5-4B under the single-phrase prompt (`results-single-phrase`). Their context blocks and the golden `expected` answer are the judge inputs.
- Prompts (measured on rubric v1; v2 only adds one correctness sentence and says "retrieved passages", structure and schema unchanged): correctness judge v1, faithfulness judge v1 (`core/judges.py`) and the claim verifier v1 (`core/verification_llm.py`, #123). 21 calls, one model resident, run by `backend/scripts/bakeoff/judge_validity.py`.
- Valid = the production strict parser accepts the reply and the finish reason is not `length`.

## Result

| Prompt | Strict-parser valid | Syntactically valid JSON matching the schema | Median s per call |
|---|---|---|---|
| correctness judge | 7/7 | 7/7 | 10.7 |
| faithfulness judge | 7/7 | 7/7 | 13.1 |
| claim verifier (#123) | 6/7 | 7/7 | 19.5 |

The one verifier failure (en-03) is a semantic reject, not a syntax error: the reply `{"verdicts": [{"id": 0, "label": "misattributed", "evidence": "c3"}]}` named, as evidence for `misattributed`, a chunk that the sentence itself cites. The all-or-nothing parser records `parse_error` for the answer, as designed (ADR-0040 §5).

Judge outputs on this sample (not a validity measure): correctness 1.0 on all 7 (the 4B answers were hand-graded correct on these items), faithfulness 1.0 on 6 and 0.0 on en-03. Nothing here says whether the judge agrees with humans; that is the kappa check (EVAL-8).

## Reading

- JSON validity of the two judge prompts is fine at this n: 14/14. The constrained decoding makes the syntax reliable; the risk is semantic (the verifier's evidence rules), at 1 in 7 here.
- With n=7 per prompt the 95% interval for a true validity rate is wide (one-sided lower bound about 60% for 7/7 and about 45% for 6/7). It supports "usable, keep measuring", not a rate. The judge-run report counts `parse_errors`, so the rate accrues on every real judge run.
- Latency on short prompts is 10-20 s per call, so a 60-answer kappa sample with both judges is about 25 minutes, plus a model swap when the generator was Qwen (one model resident, ADR-0042 §4).
- The first call of the run took 54 s (model load).

## Caveats

- One run, 7 items, 4B answers only; English and Bangla mixed, so no per-language rate.
- Gemma was not compared with another judge family here.
- Run on a 5.6 GB Docker VM with `LLAMA_ARG_CACHE_RAM=512` (ADR-0042).
