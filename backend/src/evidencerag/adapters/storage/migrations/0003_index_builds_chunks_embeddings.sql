-- Index builds, chunks, embedding cache and pipeline configs (ADR-0026, ADR-0027).
-- No ANN index on embeddings: search is an exact scan (PRD ADR-004).

CREATE TABLE index_builds (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    collection_id UUID NOT NULL,
    doc_set_hash TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    chunker_config JSONB NOT NULL,
    embed_model TEXT NOT NULL,
    embed_revision TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'building',
    environment JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,

    CONSTRAINT fk_index_builds_collection
        FOREIGN KEY (collection_id) REFERENCES collections (id) ON DELETE RESTRICT,
    -- Target of the composite FK from collections.active_build_id.
    CONSTRAINT uq_index_builds_id_collection UNIQUE (id, collection_id),
    CONSTRAINT ck_index_builds_status CHECK (status IN ('building', 'ready', 'failed')),
    CONSTRAINT ck_index_builds_finished
        CHECK ((status = 'building') = (finished_at IS NULL))
);

-- Same identity = same build, unless the earlier attempt failed.
CREATE UNIQUE INDEX uq_index_builds_identity
    ON index_builds (collection_id, doc_set_hash, config_hash)
    WHERE status <> 'failed';

-- Target of the composite FK that keeps build members inside the build's collection.
ALTER TABLE documents ADD CONSTRAINT uq_documents_id_collection UNIQUE (id, collection_id);

-- Documents of the collection when the build started (doc_set_hash can be re-checked).
CREATE TABLE index_build_documents (
    build_id UUID NOT NULL,
    document_id UUID NOT NULL,
    collection_id UUID NOT NULL,
    PRIMARY KEY (build_id, document_id),
    CONSTRAINT fk_ibd_build
        FOREIGN KEY (build_id, collection_id)
        REFERENCES index_builds (id, collection_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ibd_document
        FOREIGN KEY (document_id, collection_id)
        REFERENCES documents (id, collection_id) ON DELETE RESTRICT
);

CREATE TABLE chunks (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    build_id UUID NOT NULL,
    document_id UUID NOT NULL,
    ord INTEGER NOT NULL,
    start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL,
    token_count INTEGER NOT NULL,
    heading_path JSONB NOT NULL,
    text_hash TEXT NOT NULL,

    -- The document must be a member of the build.
    CONSTRAINT fk_chunks_build_document
        FOREIGN KEY (build_id, document_id)
        REFERENCES index_build_documents (build_id, document_id) ON DELETE RESTRICT,
    CONSTRAINT uq_chunks_build_document_ord UNIQUE (build_id, document_id, ord),
    CONSTRAINT ck_chunks_ord CHECK (ord >= 0),
    CONSTRAINT ck_chunks_span CHECK (0 <= start_char AND start_char < end_char),
    CONSTRAINT ck_chunks_token_count CHECK (token_count >= 1),
    CONSTRAINT ck_chunks_heading_path CHECK (jsonb_typeof(heading_path) = 'array')
);

-- Vector cache shared across builds, keyed by the exact model input (ADR-0026 §7).
CREATE TABLE embeddings (
    model TEXT NOT NULL,
    revision TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    vector vector(384) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (model, revision, text_hash)
);

CREATE TABLE pipeline_configs (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    name TEXT NOT NULL,
    body JSONB NOT NULL,
    config_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_pipeline_configs_name CHECK (btrim(name) <> ''),
    CONSTRAINT uq_pipeline_configs_name_hash UNIQUE (name, config_hash)
);

-- At most one active build per collection, and it must belong to that collection.
-- RESTRICT: a build cannot be removed while a collection points at it.
ALTER TABLE collections ADD COLUMN active_build_id UUID;
ALTER TABLE collections ADD CONSTRAINT fk_collections_active_build
    FOREIGN KEY (active_build_id, id)
    REFERENCES index_builds (id, collection_id) ON DELETE RESTRICT;

-- Immutability (ADR-0027 §6). ON CONFLICT DO UPDATE fires the UPDATE triggers;
-- TRUNCATE has its own statement-level trigger below.
CREATE FUNCTION index_builds_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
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
CREATE TRIGGER trg_index_builds_guard BEFORE UPDATE OR DELETE ON index_builds
    FOR EACH ROW EXECUTE FUNCTION index_builds_guard();

-- Chunks and build membership change only while the parent build is 'building'.
CREATE FUNCTION build_children_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    parent_status TEXT;
    parent_id UUID;
BEGIN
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
CREATE TRIGGER trg_chunks_guard BEFORE INSERT OR UPDATE OR DELETE ON chunks
    FOR EACH ROW EXECUTE FUNCTION build_children_guard();
CREATE TRIGGER trg_index_build_documents_guard
    BEFORE INSERT OR UPDATE OR DELETE ON index_build_documents
    FOR EACH ROW EXECUTE FUNCTION build_children_guard();

-- TRUNCATE skips row triggers, so block it explicitly.
CREATE FUNCTION no_truncate_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'TRUNCATE of % is not allowed', TG_TABLE_NAME
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
CREATE TRIGGER trg_index_builds_no_truncate BEFORE TRUNCATE ON index_builds
    FOR EACH STATEMENT EXECUTE FUNCTION no_truncate_guard();
CREATE TRIGGER trg_chunks_no_truncate BEFORE TRUNCATE ON chunks
    FOR EACH STATEMENT EXECUTE FUNCTION no_truncate_guard();
CREATE TRIGGER trg_index_build_documents_no_truncate BEFORE TRUNCATE ON index_build_documents
    FOR EACH STATEMENT EXECUTE FUNCTION no_truncate_guard();

-- Named configs are immutable too.
CREATE FUNCTION pipeline_configs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'pipeline config % is immutable', OLD.id
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
CREATE TRIGGER trg_pipeline_configs_guard BEFORE UPDATE OR DELETE ON pipeline_configs
    FOR EACH ROW EXECUTE FUNCTION pipeline_configs_guard();
CREATE TRIGGER trg_pipeline_configs_no_truncate BEFORE TRUNCATE ON pipeline_configs
    FOR EACH STATEMENT EXECUTE FUNCTION no_truncate_guard();
