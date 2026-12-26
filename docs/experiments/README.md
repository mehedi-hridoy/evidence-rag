# Experiments

## Reports

| Date | Report | What it answers |
|---|---|---|
| 2026-12-26 | [Reading as much as the topic needs](2026-12-26-scope-search.md) | Whether a word that occurs once, and a whole section, reach the language model |
| 2026-12-25 | [Answer quality of the local profile](2026-12-25-answer-quality.md) | How often answers are correct, faithful and rightly refused on both dev sets, AI-graded and provisional (#238) |
| 2026-12-23 | [Retrieval on corpus B, English and Bangla](2026-12-23-corpus-b-retrieval.md) | Baseline, the four paired comparisons, language cells, bias check and failure analysis on golden B v1 (#206) |
| 2026-12-23 | [Baseline retrieval, FastAPI golden v1](2026-12-23-baseline-fastapi-v1.md) | Vector baseline numbers, θ and budget sensitivity, determinism, timings (#51) |
| 2026-12-23 | [Retrieval comparisons, FastAPI golden v1](2026-12-23-retrieval-comparisons-fastapi-v1.md) | BM25, hybrid RRF, rerank and structure chunks against the baseline (#51) |
| 2026-12-23 | [Bangla tokens per character](2026-12-23-bangla-tokens-per-char.md) | Token density of Bangla text |
| 2026-12-23 | [Generator tokens per character](2026-12-23-generator-tokens-per-char.md) | Token density of the generator tokenizer, English against Bangla (#189) |
| 2026-12-19 | [Local model bake-off](2026-12-19-local-model-bakeoff.md) | Choice of local model |
| 2026-12-19 | [Gemma judge JSON validity](2026-12-19-gemma-judge-json-validity.md) | Whether the judge returns valid JSON |

Commands to reproduce the #51 reports (from `backend/`; full list in each report):

```
uv run --extra model python scripts/baseline51/build_indexes.py --collection exp-fastapi-v1
uv run --extra model evidencerag run --golden ../golden/fastapi/v1.jsonl --config ../configs/<name>.yaml --build <BUILD_ID>
uv run --extra model evidencerag metrics <RUN_ID> --golden ../golden/fastapi/v1.jsonl
uv run --extra model python scripts/baseline51/analyze.py --run a=<RUN_ID> --run b=<RUN_ID> --compare a=b
```


## Determinism gate (Phase 2, EVAL-13)

The gate: one fresh run and one run killed after 3 items and resumed store identical traces
(same hits, same scores, exact equality; only the `ms` timing field is ignored).

Check it with the fixture corpus (fake embedder, needs `docker compose up -d db`):

```
cd backend && uv run pytest -q tests/integration/test_determinism_gate.py
```

With the real e5 model (downloads the model on first use; skipped by default):

```
cd backend && uv run pytest -q -m model tests/integration/test_determinism_gate.py
```

Against the frozen golden set once it exists (no CLI flag for this yet). Run the same config
twice on the same build as **two separate processes**, which is the cross-process check the
pytest gate cannot make. Then compare only those two runs:

```
cd backend && G=../golden/<corpus>/v1.jsonl && B=<BUILD_ID> && C=<cfg>.yaml
R1=$(uv run evidencerag run --golden $G --config $C --build $B | awk '/^run /{print $2}')
R2=$(uv run evidencerag run --golden $G --config $C --build $B | awk '/^run /{print $2}')
psql "$EVIDENCERAG_DATABASE_URL" -c "SELECT i.question_id FROM run_items i LEFT JOIN traces t ON t.id = i.trace_id WHERE i.run_id IN ('$R1','$R2') GROUP BY i.question_id HAVING count(t.det_hash) <> 2 OR count(DISTINCT t.det_hash) <> 1"
```

The query must return zero rows. A question appears if its hashes differ **or** if either run
left it without a trace (failed or unfinished), so a partial run cannot pass by having one
hash. Each `run` line must also report `failed=0 unfinished=0`. `det_hash` ignores `ms`,
`*_ms`, `*_at` and `llm_call`.

To also test a resume, Ctrl-C the second `run` and finish it with `--resume <RUN_ID>`,
passing the same `--golden` and `--config` flags; use that run id as `R2`.

## Retrieval regression gate (WB-8)

CI runs `backend/tests/integration/test_retrieval_gate.py` after the full test suite. It does
retrieval-only runs (BM25 and hybrid with the fake embedder, no LLM, no network) over a committed fixture
corpus and golden of `backend/tests/baselines/gate_corpus.txt`, then compares the mean `recall_at_budget`
and `mrr_at_k` (budget 1000, theta 0.5) with `backend/tests/baselines/retrieval_gate.json`.
The tolerance is 0: BM25 and the fake embedder are deterministic (Phase 2 determinism gate), so
any change in these numbers is a real behavior change. A drop fails with a per-metric diff
(`bm25.mrr_at_k: baseline 1.000000 -> measured 0.5...`). A rise also fails, so improvements are
adopted on purpose rather than by accident.

Run it locally (needs `docker compose up -d db`):

```
cd backend && uv run pytest -q tests/integration/test_retrieval_gate.py
```

Update the baseline (rewrites the JSON; review the diff in the PR):

```
cd backend && UPDATE_RETRIEVAL_BASELINE=1 uv run pytest -q tests/integration/test_retrieval_gate.py -k match_baseline
```

Updating is legitimate only for an intentional change: an improvement backed by a paired
comparison (`evidencerag compare`, bootstrap interval and McNemar, on the frozen golden set), or
a deliberate change to the fixture corpus, golden or gated metrics. Link that comparison in the
PR. Never update the baseline to make a regression pass.

The fixture is a committed corpus of 40 short sentences (`backend/tests/baselines/gate_corpus.txt`)
with shared vocabulary and 26 questions (`gate_questions.json`); retrieval_k is 8, so ranking
quality matters. BM25 scores below 1.0 on `mrr_at_k`, and the tests prove that k=2, `bm25_b=0`
and a reversed ranking each fail the gate.

The frozen-golden gate (#170) runs in the same CI step: `tests/integration/test_retrieval_gate_golden.py`
ingests the committed subset `backend/tests/baselines/fastapi_gate_subset/` (50 files, about 318 KB, FastAPI
docs `0.165.0`; `MANIFEST.json` lists the pinned commit and every file with its sha256: the 38 documents cited
by golden v1 plus 12 distractors) with the real markdown parser and structure chunker (whitespace tokenizer, no
model download), and gates BM25 only on the dev split of `golden/fastapi/v1.jsonl` (sha256 checked) against
`backend/tests/baselines/retrieval_gate_golden.json`, tolerance 0. Refresh after an intentional change:

```
cd backend && UPDATE_RETRIEVAL_BASELINE=1 uv run pytest -q -k match_baseline tests/integration/test_retrieval_gate_golden.py
```

Same rules as above: review the diff and link the run comparison in the PR. Changing the subset means
regenerating `MANIFEST.json` and the baseline together (`python backend/scripts/gate_subset.py <fastapi checkout at the
pinned commit>` rewrites the files and the manifest; `LICENSE` is the upstream MIT notice and stays); the golden itself
is frozen (new version = new gate). Subset metrics (50 files, distractors capped at 12) are not comparable to
full-corpus run reports.
