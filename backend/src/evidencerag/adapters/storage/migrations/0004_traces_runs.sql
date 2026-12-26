-- Traces, runs, run items and metric values (ADR-0028).
-- Runs and traces keep their build alive (RESTRICT) so evaluation stays reproducible.

CREATE TABLE traces (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    origin TEXT NOT NULL,
    build_id UUID NOT NULL REFERENCES index_builds (id) ON DELETE RESTRICT,
    config_hash TEXT NOT NULL,
    query TEXT NOT NULL,
    rewritten_query TEXT,
    stages JSONB NOT NULL,
    schema_version INTEGER NOT NULL,
    det_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT ck_traces_origin CHECK (origin IN ('chat', 'eval')),
    CONSTRAINT ck_traces_stages_object CHECK (jsonb_typeof(stages) = 'object'),
    CONSTRAINT ck_traces_schema_version CHECK (schema_version >= 1)
);

CREATE INDEX ix_traces_build_det_hash ON traces (build_id, det_hash);

-- Traces are immutable and never rewritten in place (ADR-0028 §1).
CREATE FUNCTION traces_reject_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'traces are immutable' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_traces_immutable
    BEFORE UPDATE OR DELETE ON traces
    FOR EACH ROW EXECUTE FUNCTION traces_reject_change();

CREATE TRIGGER trg_traces_no_truncate
    BEFORE TRUNCATE ON traces
    FOR EACH STATEMENT EXECUTE FUNCTION traces_reject_change();


CREATE TABLE runs (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    build_id UUID NOT NULL REFERENCES index_builds (id) ON DELETE RESTRICT,
    config_hash TEXT NOT NULL,
    dataset TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    split TEXT NOT NULL,
    git_commit TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    environment JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,

    CONSTRAINT ck_runs_status CHECK (status IN ('running', 'completed', 'incomplete'))
);


CREATE TABLE run_items (
    run_id UUID NOT NULL,
    question_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    trace_id UUID,
    error TEXT,

    PRIMARY KEY (run_id, question_id),

    CONSTRAINT fk_run_items_run
        FOREIGN KEY (run_id) REFERENCES runs (id) ON DELETE RESTRICT,
    CONSTRAINT fk_run_items_trace
        FOREIGN KEY (trace_id) REFERENCES traces (id) ON DELETE RESTRICT,
    CONSTRAINT ck_run_items_status CHECK (status IN ('pending', 'done', 'failed')),
    CONSTRAINT ck_run_items_done_has_trace CHECK (status <> 'done' OR trace_id IS NOT NULL)
);


CREATE TABLE metric_values (
    trace_id UUID NOT NULL,
    metric TEXT NOT NULL,
    metric_version INTEGER NOT NULL,
    params_hash TEXT NOT NULL,
    params JSONB NOT NULL,
    value DOUBLE PRECISION,  -- NULL means "not applicable"; a missing row means "not computed"
    computed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (trace_id, metric, metric_version, params_hash),

    CONSTRAINT fk_metric_values_trace
        FOREIGN KEY (trace_id) REFERENCES traces (id) ON DELETE RESTRICT
);
