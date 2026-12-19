# Local model bake-off harness (#137, ADR-0041 section 7)

Runs a fixed 40-item question set through each pinned Ollama model with the chat prompt and
sampling, and records speed, abstention, citation and language behaviour. Correctness is graded
by hand. Everything runs in the foreground and is resumable (a finished model x item pair is
skipped on rerun).

Files: `build_questions.py` (deterministic, seed 42) -> `questions.jsonl` (40 items);
`run.py` (one model per command); `summarize.py` (summary and grading sheet);
`_compat.py` (project imports and the single-phrase prompt variant). Output goes to `results/`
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

From `backend/`, with the Ollama container up (`evidencerag-llm`, port 11434) and
`LLAMA_ARG_CACHE_RAM=512` set on it (llama-server's default prompt cache of 8 GiB exceeds a
5.6 GB Docker VM and the process is OOM-killed after about 20 requests). Models are registered
already (`evidencerag llm setup --ollama "docker exec -i evidencerag-llm ollama" --num-thread 4
--only <name>`). Run **one model at a time** and stop the previous one first
(`docker exec evidencerag-llm ollama stop <model>`); never stop the container. Never run two
generations in parallel (4 cores).

```
cd backend
for M in erag-qwen3.5-2b-q4km erag-qwen3.5-4b-q4km erag-gemma4-e4b-q4km; do
  timeout 3000 uv run python scripts/bakeoff/run.py --model $M
  docker exec evidencerag-llm ollama stop $M
done
uv run python scripts/bakeoff/summarize.py     # results/summary.md + results/grading-sheet.csv
```

`erag-qwen3.5-9b-q4km` does not fit a 5.6 GB VM (OOM-killed on the first requests); run it only
on a host with at least 16 GB. Prompt variant: `BAKEOFF_PROMPT=single-phrase` (default is the
chat prompt on dev); write to another dir with `--out scripts/bakeoff/results-single-phrase`.
A subset: add `--ids en-01,bn-01`. Interrupted: rerun the same command (rows that errored are
rerun). The chat code path (`OpenAICompatClient`, `/v1`) instead of Ollama's native
`/api/chat`: add `--path adapter` (no prompt tok/s then).

Grading: fill the `correct` column (1 or 0) of `results/grading-sheet.csv`, save the graded rows
as `results/grades.csv` (`model,id,correct`), and rerun `summarize.py`.

## What is recorded per row

Answer text, `prompt_tok_s` and `decode_tok_s` (Ollama native counters), `first_token_s` and
`total_s` (client wall clock, request to first content and to the end), `load_s`, token counts,
`abstained` (`is_abstention`: the whole answer is the abstain phrase), `has_marker` and
`valid_markers` (`[cN]` with N in 1..4), `answer_language` / `language_match`
(`text_language` on the answer without markers), `thinking_seen`, `prompt_variant`, the sampling
settings, and `error`. A stream that ends without Ollama's final `done` message is recorded
with `error: "truncated_stream"`; `summarize.py` excludes errored rows (and older native rows
with no finish reason) from every metric and shows an errors count per model. Sampling:
temperature 0, seed 42, thinking off, `num_thread` 4, `num_ctx` 8192, `num_predict` 600. A
2-token warm-up request (not recorded) loads the model first.

## Results and duration

See `docs/experiments/2026-12-19-local-model-bakeoff.md`. Measured on short prompts (median
about 363 prompt tokens), a full 40-item run took about 4 min (2B), 6 min (Gemma E4B) and
7-8 min (4B), model loads excluded. Real chat prompts are about 2.5k tokens, so expect first-token times several
times higher there.

## Limits

- Gemma JSON validity (LLM verifier, `core/verification_llm.py`) is not measured here.
- Citation presence counts markers, not whether the cited block supports the sentence.
- Only 8 unanswerable items; Bangla passages are synthetic; dialect items need native review.
