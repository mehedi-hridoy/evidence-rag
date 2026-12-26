-- Chat persistence (ADR-0030): conversations, messages, generations, citations, llm_calls.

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
