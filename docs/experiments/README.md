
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

Against the frozen golden set once it exists (no CLI flag for this yet: run the same config
twice on the same build, then ask Postgres for questions whose `det_hash` differs):

```
cd backend && G=../golden/<corpus>/v1.jsonl && B=<BUILD_ID> && C=<cfg>.yaml && \
  uv run evidencerag run --golden $G --config $C --build $B && \
  uv run evidencerag run --golden $G --config $C --build $B && \
  psql "$EVIDENCERAG_DATABASE_URL" -c "SELECT i.question_id FROM run_items i JOIN traces t ON t.id = i.trace_id JOIN runs r ON r.id = i.run_id WHERE r.build_id = '$B' GROUP BY i.question_id HAVING count(DISTINCT t.det_hash) > 1"
```

The query must return zero rows. `det_hash` ignores `ms`, `*_ms`, `*_at` and `llm_call`. To also
test a resume, Ctrl-C the second `run` and finish it with `--resume <RUN_ID>`.
