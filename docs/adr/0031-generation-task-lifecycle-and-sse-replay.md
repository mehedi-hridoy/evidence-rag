# ADR-0031: Generation Task Lifecycle, Cancellation and SSE Replay

- **Status:** Proposed
- **Date:** 2026-12-12

## Context

ADR-016 makes each generation an in-process asyncio task, and ADR-018 makes the stream typed SSE events with a per-generation `seq`, replayable "from the in-memory buffer while the generation runs". PRD §7 adds Stop, a 15 s heartbeat, separate first-token and total timeouts, and the rule that a generation still `streaming` at startup becomes `failed`/`interrupted`. Left open: where the replay log lives, how a client that reconnects after the task ended is served, how Stop races with completion, what graceful shutdown does, and how many server processes are allowed.

## Options considered

- **Event log in memory (ADR-018 as written):** no writes while streaming. A late reconnect cannot replay deltas, so the client reads the finished message from REST.
- **Event log in Postgres (`generation_events` table):** full replay at any time, at the cost of one insert per delta (hundreds per answer), or a batching flusher with its own failure modes. It also gives no durability benefit, because the task itself dies with the process (ADR-016). It adds a write-heavy table and a migration for a gain the client already gets from `GET /messages`.
- **Keep finished buffers for a TTL:** this covers a short gap after completion, but it is a timer and memory policy to tune. It is not needed once the terminal state is in the database before the buffer is dropped (see Decision 4).
- **Cancel by flag polling vs `Task.cancel()`:** a flag is only seen between chunks, so a stalled provider read never sees it. `Task.cancel()` interrupts the pending `await` and closes the HTTP stream through the iterator's `finally`/`aclose()`.

## Decision

1. **In-memory log, no event table.** This confirms ADR-018. `services/generations.py` holds a `GenerationRegistry`: `dict[GenerationId, LiveGeneration]`. `LiveGeneration` owns the `asyncio.Task` (a strong reference, so the task is never garbage-collected), a pure `core.events.EventLog` (append assigns `seq = 1, 2, ...`; `since(after_seq)` returns a slice), an `asyncio.Event` that is swapped on each append to wake subscribers, and a `phase` of `running` or `finishing`.
2. **Only the orchestrator task appends.** Seqs are therefore gap-free and their order is total. Heartbeats are written by the SSE layer only and carry **no `id:` line**, so they never move the client's `Last-Event-ID`.
3. **Subscribe:** `GET /generations/{id}/events` with an optional `Last-Event-ID` header (a non-negative integer, else 422 `validation_error`). If the generation is live, the endpoint sends `since(last_id)`, then live events, until the terminal event, then closes. A disconnect only ends that subscriber; the task keeps running.
4. **Terminal order: commit first, then emit, then drop.** The task commits the terminal transaction (ADR-0030 rule 2, including `last_event_seq`), then appends the terminal event(s), then removes itself from the registry. So any subscriber that misses the registry finds a terminal row in the database.
5. **Not live:** if the row is terminal and `Last-Event-ID < last_event_seq`, the endpoint sends **one** synthesized terminal event, rebuilt from the row (and from `citations` for `verification.completed`), with `id: last_event_seq`, then closes. Otherwise it closes with no events. A `streaming` row that is not live returns 409 `generation_not_live`. Client rule: **on any terminal event, refetch the message over REST.** That rule covers the live and the late case identically.
6. **Stop:** `POST /generations/{id}/cancel`. If the generation is live and `phase == "running"`, call `task.cancel()` and await the task (at most `generation_cancel_wait_s`, default 5 s). The task's `except CancelledError` path runs its terminal transaction (`cancelled`, partial text, partial trace, citations) under `asyncio.shield`, emits `generation.cancelled`, then re-raises. If `phase == "finishing"` (the terminal transaction has started), Stop is a no-op. The check-and-cancel runs with no `await` between the two, so the single event loop makes it atomic. Stop always responds `200 {"generation_id", "status"}` with the status it found, so it is idempotent. Unknown ID: 404 `generation_not_found`.
7. **Timeouts:** the LLM adapter enforces the first-token timeout and retries only before the first token (PLT-1). The orchestrator wraps the generate step in `asyncio.timeout(llm_total_timeout_s)`. Either timeout ends the generation as `failed` with code `llm_timeout`, keeping the partial text.
8. **Shutdown:** in the FastAPI lifespan exit, `registry.shutdown()` marks every live generation `interrupt=True`, cancels it, and waits up to `generation_shutdown_grace_s`. The cancel path persists `failed`/`interrupted` instead of `cancelled` when `interrupt` is set. **Startup:** before serving, one `UPDATE generations SET status='failed', error='interrupted', finished_at=NOW() WHERE status='streaming'`.
9. **One server process.** Decision 8's startup sweep and the in-memory registry are only correct with a single worker. Run `uvicorn` without `--workers`. A second instance would fail the first instance's live generations.
10. **Connections:** the task never holds a pool connection across an `await` on the LLM. It takes one for the retrieval reads and one for the terminal transaction.

## Consequences (trade-offs accepted)

- Zero database writes per token. Replay after completion gives the terminal event only, and the text comes from REST. This is the ADR-018 cost, now with an exact rule.
- Restart loses running generations (ADR-016). They show as `failed`/`interrupted`, and the user can resend (or regenerate in Phase 5).
- Single process only. Horizontal scale needs a broker and supersedes this ADR.
- The cancel path does I/O inside a `CancelledError` handler, which is easy to get wrong. It is covered by tests: cancel before the first token, cancel mid-stream, cancel after completion, and a double cancel.

## Revisit if

- More than one API instance is needed (supersede ADR-016, ADR-018 and this ADR together).
- Users need token-level replay of finished answers (for example a "replay" view). Then add an event table.
