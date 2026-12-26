# ADR-0030: Chat Persistence Schema (Conversations, Messages, Generations, Citations, LLM Calls)

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

Phase 3 (PRD §13, weeks 7-9) needs chat state in Postgres: "ask, stream, cite, persist, reload". PRD §6 lists `conversations`, `messages`, `generations`, `citations` and `llm_calls` with key columns only, and ADR-014 fixes that message, generation and trace are separate entities. Several details are open and need deciding before migration `0006`:

- CHAT-8 (one active generation per conversation, 409 on a second send) needs a race-free check.
- `messages.seq` must be gap-free and unique under concurrent sends.
- Traces are immutable (ADR-0028 §1), and PRD §6 shows trace stages pointing at `llm_call` row IDs while `llm_calls` points at `trace_id`. Both sides are minted by Postgres (ADR-0020), so one side must be written first.
- Citations must map an answer's `[cN]` markers to chunk spans (ANS-1) before any verifier exists (the NLI verifier is Phase 6).
- PRD §8 asks for an `Idempotency-Key` on send.

PLT-1 owns `0005_llm_cache.sql` (the response cache). It does **not** create `llm_calls`; this ADR does.

## Options considered

- **CHAT-8 check:** (a) `SELECT` for a streaming generation, then insert; racy under two concurrent sends. (b) Lock the conversation row and check; correct but relies on every writer taking the lock. (c) Denormalise `conversation_id` onto `generations` and add a partial unique index `WHERE status = 'streaming'`; the database enforces it for every writer. Chosen: (b) for `seq` allocation plus (c) as the guarantee.
- **Trace and `llm_calls` link direction:** (a) insert `llm_calls` with `trace_id NULL`, build the trace with their IDs, insert it, then back-fill `trace_id`; three statements and a nullable FK. (b) The link lives only on `llm_calls (trace_id, stage)`, and trace stages carry no `llm_call` key. Chosen: (b). ADR-0028 §4 already drops `llm_call` from `det_hash`, so nothing depends on the key, and the trace is written first in a single direction.
- **Assistant text location:** in `messages.content` (overwritten by regenerate) or in `generations.text` (one row per attempt). Chosen: generations, per ADR-014; `messages.content` is user-only.
- **Citations before verification:** wait for Phase 6, or store marker-to-chunk mappings now with `verdict NULL`. Chosen: store now; Phase 6 fills `verdict`.

## Decision

Migration `0006_conversations.sql` (plain SQL, ADR-011; UUIDv7 from Postgres, ADR-0020; RESTRICT everywhere, ADR-0029):

```sql
CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    collection_id UUID NOT NULL REFERENCES collections (id) ON DELETE RESTRICT,
    pipeline_config_id UUID NOT NULL REFERENCES pipeline_configs (id) ON DELETE RESTRICT,
    title TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_conversations_activity ON conversations (last_activity_at DESC, id DESC);

CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    conversation_id UUID NOT NULL REFERENCES conversations (id) ON DELETE RESTRICT,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT,                       -- user turns only; assistant text lives in generations
    active_generation_id UUID,          -- FK added below (circular)
    idempotency_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_messages_conversation_seq UNIQUE (conversation_id, seq),
    CONSTRAINT uq_messages_id_conversation UNIQUE (id, conversation_id),
    CONSTRAINT ck_messages_seq CHECK (seq >= 1),
    CONSTRAINT ck_messages_role CHECK (role IN ('user', 'assistant')),
    CONSTRAINT ck_messages_content CHECK ((role = 'user') = (content IS NOT NULL)),
    CONSTRAINT ck_messages_idem_user CHECK (idempotency_key IS NULL OR role = 'user')
);
CREATE UNIQUE INDEX uq_messages_idempotency
    ON messages (conversation_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE TABLE generations (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    message_id UUID NOT NULL,
    conversation_id UUID NOT NULL,      -- denormalised for the CHAT-8 index
    build_id UUID NOT NULL REFERENCES index_builds (id) ON DELETE RESTRICT,  -- pinned at send
    trace_id UUID REFERENCES traces (id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'streaming',
    text TEXT NOT NULL DEFAULT '',
    finish_reason TEXT,
    error TEXT,                         -- an error code, e.g. 'llm_timeout', 'interrupted'
    last_event_seq INTEGER,             -- seq of the terminal SSE event (ADR-0031)
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    CONSTRAINT uq_generations_id_message UNIQUE (id, message_id),
    CONSTRAINT fk_generations_message FOREIGN KEY (message_id, conversation_id)
        REFERENCES messages (id, conversation_id) ON DELETE RESTRICT,
    CONSTRAINT ck_generations_status
        CHECK (status IN ('streaming', 'completed', 'cancelled', 'failed')),
    CONSTRAINT ck_generations_finished CHECK ((status = 'streaming') = (finished_at IS NULL)),
    CONSTRAINT ck_generations_completed
        CHECK (status <> 'completed' OR (trace_id IS NOT NULL AND finish_reason IS NOT NULL)),
    CONSTRAINT ck_generations_failed CHECK (status <> 'failed' OR error IS NOT NULL)
);
CREATE UNIQUE INDEX uq_generations_one_streaming
    ON generations (conversation_id) WHERE status = 'streaming';
CREATE INDEX ix_generations_message ON generations (message_id);

-- The shown generation must belong to the message.
ALTER TABLE messages ADD CONSTRAINT fk_messages_active_generation
    FOREIGN KEY (active_generation_id, id) REFERENCES generations (id, message_id)
    ON DELETE RESTRICT;

CREATE TABLE citations (
    generation_id UUID NOT NULL REFERENCES generations (id) ON DELETE RESTRICT,
    sentence_idx INTEGER NOT NULL,
    marker TEXT NOT NULL,               -- 'c3'
    sentence_start INTEGER NOT NULL,    -- char offsets into generations.text
    sentence_end INTEGER NOT NULL,
    chunk_id UUID REFERENCES chunks (id) ON DELETE RESTRICT,  -- NULL: marker matched no context chunk
    verdict TEXT,                       -- NULL until a verifier runs (Phase 6)
    PRIMARY KEY (generation_id, sentence_idx, marker),
    CONSTRAINT ck_citations_span CHECK (0 <= sentence_start AND sentence_start < sentence_end),
    CONSTRAINT ck_citations_verdict CHECK (verdict IS NULL OR verdict IN
        ('supported', 'misattributed', 'unsupported', 'uncited'))
);

CREATE TABLE llm_calls (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    trace_id UUID NOT NULL REFERENCES traces (id) ON DELETE RESTRICT,
    stage TEXT NOT NULL,                -- 'generate' now; 'rewrite', 'verify', 'judge' later
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    input_tokens INTEGER,               -- NULL when the provider never reported usage
    output_tokens INTEGER,
    first_token_ms DOUBLE PRECISION,
    ms DOUBLE PRECISION NOT NULL,
    cost_usd NUMERIC(12, 6),
    cache_hit BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_llm_calls_stage CHECK (btrim(stage) <> '')
);
CREATE INDEX ix_llm_calls_trace ON llm_calls (trace_id, stage);
```

Write rules:

1. **Send** is one transaction: `SELECT ... FROM conversations WHERE id = $1 FOR UPDATE`; if an `Idempotency-Key` row exists, return its IDs; next `seq = COALESCE(MAX(seq), 0) + 1`; insert the user message (`seq`), the assistant message (`seq + 1`, `content NULL`), the generation (`streaming`, pinned `build_id`), then set `active_generation_id` and `last_activity_at`. A `unique_violation` on `uq_generations_one_streaming` maps to 409 `generation_in_progress`.
2. **Terminal transitions** are one transaction each and always conditional: `UPDATE generations SET ... WHERE id = $1 AND status = 'streaming'`. Zero rows means another path (startup sweep, shutdown) already ended it; the caller rolls back. A terminal generation is never updated again, except that Phase 6 updates `citations.verdict`.
3. **Order inside the terminal transaction:** insert trace, then `llm_calls (trace_id, stage)`, then update the generation (`trace_id`, `text`, `status`, ...), then insert citations, then bump `conversations.last_activity_at`.
4. **Trace stages carry no `llm_call` key.** The trace viewer joins `llm_calls` on `(trace_id, stage)`. This removes the illustrative `llm_call` key from PRD §6's trace shape. It is not a trace schema bump, because no stored trace has it.
5. **Citation marker `cN`** maps to `context.chunks[N-1]` of the generation's trace (ADR-0032). A marker outside `1..len(chunks)` is stored with `chunk_id NULL`. Citations are written for every terminal generation that has text, including partial text from cancel and fail.

## Consequences (trade-offs accepted)

- CHAT-8 holds for every writer, including future regenerate, without application locking.
- `generations.conversation_id` duplicates `messages.conversation_id`; the composite FK keeps them consistent.
- `citations.chunk_id` is not checked by the database to belong to the generation's build. The service guarantees it by mapping through the trace's context.
- A sentence with no marker has no row, so Phase 6's `uncited` verdict will need either a sentinel row or a per-sentence table. That is deferred to the verifier ADR.
- PRD §7 step 9 persists verification after the immutable trace is written, so Phase 6 cannot add a `verify` stage to the same trace. The verifier ADR must choose between the `citations` table as the record, or writing the trace after verification.
- Conversations, like documents, cannot be deleted in v1 (ADR-0029 reasoning: traces and builds are pinned).

## Revisit if

- Regenerate (CHAT-6, Phase 5) needs "latest successful generation" rather than the stored `active_generation_id`.
- Per-sentence verdicts need rows for uncited sentences.
