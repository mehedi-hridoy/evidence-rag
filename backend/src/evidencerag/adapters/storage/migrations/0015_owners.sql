-- Private spaces (ADR-0069). NULL: the operator's own data, visible to nobody in demo mode.
ALTER TABLE collections ADD COLUMN owner TEXT;
ALTER TABLE collections ADD CONSTRAINT ck_collections_owner
    CHECK (owner ~ '^(sample|[vg]:[0-9a-f]{64})$');
CREATE INDEX ix_collections_owner ON collections (owner, id DESC)
    WHERE owner IS NOT NULL AND deleted_at IS NULL;

ALTER TABLE conversations ADD COLUMN owner TEXT;
ALTER TABLE conversations ADD CONSTRAINT ck_conversations_owner
    CHECK (owner ~ '^(sample|[vg]:[0-9a-f]{64})$');
CREATE INDEX ix_conversations_owner ON conversations (owner, last_activity_at DESC, id DESC)
    WHERE owner IS NOT NULL AND deleted_at IS NULL;
