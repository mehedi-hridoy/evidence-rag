-- LLM response cache (PLT-1). Key is sha256 of the canonical request JSON.

CREATE TABLE llm_cache (
    key TEXT PRIMARY KEY,
    request JSONB NOT NULL,
    response_text TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    finish_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
