# Local model bake-off harness (#137, ADR-0041 section 7)

Runs a fixed 40-item question set through each pinned Ollama model with the chat prompt and
sampling, and records speed, abstention, citation and language behaviour. Correctness is graded
by hand. Everything runs in the foreground and is resumable (a finished model x item pair is
skipped on rerun).

Files: `build_questions.py` (deterministic, seed 42) -> `questions.jsonl` (40 items);
`run.py` (one model per command); `summarize.py` (summary and grading sheet);
`_compat.py` (fallbacks for code in open PR #150; see Limits). Output goes to `results/`
(git-ignored).

## Question set

20 English + 20 Bangla (language = question language). Each carries `id, lang, register,
cross_language, answerable, question, contexts, expected` plus `source`. Contexts are labelled
`c1..c4` in shuffled order.

- English: 14 answerable and 4 unanswerable FastAPI-docs items from
  `golden/fastapi/drafting/candidates.jsonl` (gold evidence + 3 distractors from other
  documents; unanswerable items get 4 distractors and no gold). Source licence: FastAPI docs, MIT.
  Plus 2 English questions over Bangla context.
- Bangla: 9 standard, 5 dialect/colloquial/code-mixed, 4 unanswerable (related passage present,
  answer absent), plus 2 Bangla questions over English context. Passages are **synthetic**
  (written for this bake-off from common knowledge, CC0), not copied from Wikipedia: no web
  fetch was available. Dialect items (Chittagonian bn-11, Sylheti bn-12, colloquial bn-10/13/18,
  code-mixed bn-14) were written by an LLM and **need native-speaker review**.
- Totals: 4 cross-language, 8 unanswerable (4 per language), 6 non-standard registers.

## Commands

From `backend/`, with the Ollama container up (`evidencerag-llm`, port 11434). Models are
registered already (`evidencerag llm setup --ollama "docker exec -i evidencerag-llm ollama"
--num-thread 4 --only <name>`). Run the four models one after another, never in parallel (one
generation at a time, 4 cores).

```
cd backend
for M in erag-qwen3.5-2b-q4km erag-qwen3.5-4b-q4km erag-qwen3.5-9b-q4km erag-gemma4-e4b-q4km; do
  timeout 3000 uv run python scripts/bakeoff/run.py --model $M
done
uv run python scripts/bakeoff/summarize.py     # results/summary.md + results/grading-sheet.csv
```

One model: `timeout 3000 uv run python scripts/bakeoff/run.py --model erag-qwen3.5-9b-q4km`.
A subset: add `--ids en-01,bn-01`. Interrupted: rerun the same command. The chat code path
(`OpenAICompatClient`, `/v1`) instead of Ollama's native `/api/chat`: add `--path adapter`
(no prompt tok/s then). On the sample both paths gave identical text and token counts.

Grading: fill the `correct` column (1 or 0) of `results/grading-sheet.csv`, save the graded rows
as `results/grades.csv` (`model,id,correct`), and rerun `summarize.py`.

## What is recorded per row

Answer text, `prompt_tok_s` and `decode_tok_s` (Ollama native counters), `first_token_s` and
`total_s` (client wall clock, request to first content and to the end), `load_s`, token counts,
`abstained` (`is_abstention`: the whole answer is the abstain phrase), `has_marker` and
`valid_markers` (`[cN]` with N in 1..4), `answer_language` / `language_match`
(`text_language` on the answer without markers), `thinking_seen`, the sampling settings, and
`prompt_source`. Sampling: temperature 0, seed 42, thinking off, `num_thread` 4, `num_ctx` 8192,
`num_predict` 600. A 2-token warm-up request (not recorded) loads the model first.

## Sample result (4B, 4 items, `--path native`)

| item | prompt tok/s | decode tok/s | first token s | total s |
|---|---|---|---|---|
| en-01 | 67.7 | 7.4 | 4.1 | 7.1 |
| en-11 | 113.0 | 7.2 | 2.6 | 6.5 |
| bn-01 | 65.1 | 7.1 | 7.5 | 13.5 |
| bn-15 (unanswerable) | 60.2 | 6.8 | 8.6 | 15.9 |

bn-15 shows why abstention is scored strictly: the 4B model wrote a Bangla sentence and then
the Bangla abstain phrase, which is not an abstention. Gemma E4B on en-01 / bn-15: decode 5.9 /
5.7 tok/s, prefill about 45 tok/s, and on bn-15 it abstained but in English (language mismatch).

## Estimated duration of the full run (40 items per model)

From the sample: 4B takes about 11 s per item (mean 10.8 s), so about 7 min. Others scale with
decode and prefill speed: 2B about 4 min, 9B about 2.3x the 4B (about 17 min), Gemma E4B about
1.4x (about 11 min, measured 5.8 vs 7.2 tok/s decode). Add about 1 min per model for the load
and the 60 s of cold prefill on the first item. Expect about 45 min in total; the 4 samples
only had short answers, so allow up to 90 min.

## Limits

- Gemma JSON validity (verifier) is not measured: the LLM verifier (`core/verification_llm.py`,
  PR #153) is not merged. After it merges, run it over `results/*.jsonl` answers with the
  Gemma model and report validity and speed.
- PR #150 (language-aware prompt, `text_language`, `is_abstention`, Bangla abstain phrase) is
  not merged. `_compat.py` mirrors them (`prompt_source` = `mirror-of-pr-150` in each row).
  After the merge the real code is used automatically, and the mirror is dead code to delete.
- Citation presence counts markers, not whether the cited block supports the sentence.
