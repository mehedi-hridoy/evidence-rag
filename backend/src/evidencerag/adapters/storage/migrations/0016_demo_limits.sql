-- Daily limits and erasing on the public demo (ADR-0069 decisions 5-7).

-- One row per Pacific day, scope and kind. subject: the owner, the network, or '' for the site.
CREATE TABLE usage (
    day DATE NOT NULL,
    scope TEXT NOT NULL CONSTRAINT ck_usage_scope CHECK (scope IN ('owner', 'network', 'site')),
    subject TEXT NOT NULL,
    kind TEXT NOT NULL
        CONSTRAINT ck_usage_kind CHECK (kind IN ('questions', 'passages', 'files', 'items')),
    used INTEGER NOT NULL CONSTRAINT ck_usage_used CHECK (used >= 0),
    PRIMARY KEY (day, scope, subject, kind)
);

-- A trace's owner is found through its generation; deletes check these references.
CREATE INDEX ix_generations_trace ON generations (trace_id) WHERE trace_id IS NOT NULL;
CREATE INDEX ix_citations_chunk ON citations (chunk_id) WHERE chunk_id IS NOT NULL;

-- Why a build failed, when the reason is one the person can act on.
ALTER TABLE index_builds ADD COLUMN error_message TEXT;

-- Real deletion: only in a transaction that ran SET LOCAL evidencerag.purge = 'on'.
CREATE FUNCTION purge_requested() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT COALESCE(current_setting('evidencerag.purge', true), '') = 'on'
$$;

CREATE OR REPLACE FUNCTION traces_reject_change() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF purge_requested() AND OLD.origin = 'chat' THEN
            RETURN OLD;
        END IF;
    END IF;
    RAISE EXCEPTION 'traces are immutable' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION index_builds_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF purge_requested() AND EXISTS (
            SELECT 1 FROM collections
            WHERE id = OLD.collection_id AND owner ~ '^[vg]:'
        ) THEN
            RETURN OLD;
        END IF;
    END IF;
    IF OLD.status <> 'building' THEN
        RAISE EXCEPTION 'index build % is immutable', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF NEW.status = 'building'
       OR NEW.id IS DISTINCT FROM OLD.id
       OR NEW.collection_id IS DISTINCT FROM OLD.collection_id
       OR NEW.doc_set_hash IS DISTINCT FROM OLD.doc_set_hash
       OR NEW.config_hash IS DISTINCT FROM OLD.config_hash
       OR NEW.chunker_config IS DISTINCT FROM OLD.chunker_config
       OR NEW.embed_model IS DISTINCT FROM OLD.embed_model
       OR NEW.embed_revision IS DISTINCT FROM OLD.embed_revision
       OR NEW.environment IS DISTINCT FROM OLD.environment
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'index build % may only move from building to ready or failed', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION build_children_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    parent_status TEXT;
    parent_id UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF purge_requested() AND EXISTS (
            SELECT 1 FROM index_builds b JOIN collections c ON c.id = b.collection_id
            WHERE b.id = OLD.build_id AND c.owner ~ '^[vg]:'
        ) THEN
            RETURN OLD;
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.build_id IS DISTINCT FROM OLD.build_id THEN
        RAISE EXCEPTION 'build_id is immutable' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    parent_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.build_id ELSE NEW.build_id END;
    -- FOR SHARE blocks a concurrent mark_ready/failed until this transaction ends,
    -- and waits for one already in flight, so no row commits into a finished build.
    SELECT status INTO parent_status FROM index_builds WHERE id = parent_id FOR SHARE;
    IF parent_status IS DISTINCT FROM 'building' THEN
        RAISE EXCEPTION 'index build % is immutable', parent_id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;
