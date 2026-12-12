-- Run-item integrity (ADR-0028 §6) and finite metric values (§7).

-- A trace belongs to at most one run item: a resumed run can never attach the same trace
-- twice, and a trace is never shared between questions.
CREATE UNIQUE INDEX uq_run_items_trace ON run_items (trace_id) WHERE trace_id IS NOT NULL;

-- A finished item is final: it keeps its identity, status and trace (only `error` may change),
-- and it cannot be deleted.
CREATE FUNCTION run_items_done_is_final() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'done' THEN
            RAISE EXCEPTION 'a done run item cannot be deleted'
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status = 'done' AND (
        NEW.status <> 'done'
        OR NEW.trace_id IS DISTINCT FROM OLD.trace_id
        OR NEW.run_id <> OLD.run_id
        OR NEW.question_id <> OLD.question_id
    ) THEN
        RAISE EXCEPTION 'a done run item cannot change' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_run_items_done_is_final
    BEFORE UPDATE OR DELETE ON run_items
    FOR EACH ROW EXECUTE FUNCTION run_items_done_is_final();

-- NULL means "not applicable"; NaN and infinities are never stored.
ALTER TABLE metric_values ADD CONSTRAINT ck_metric_values_finite
    CHECK (value IS NULL OR value NOT IN ('NaN'::float8, 'Infinity'::float8, '-Infinity'::float8));
