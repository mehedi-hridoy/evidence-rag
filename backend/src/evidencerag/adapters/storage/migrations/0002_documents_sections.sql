-- Heading sections per document: [{"heading_path": [...], "start": 0, "end": 120}, ...]
-- They tile documents.text and cannot be recomputed later without re-uploading.
ALTER TABLE documents ADD COLUMN sections JSONB NOT NULL
    CONSTRAINT ck_documents_sections_nonempty_array
    CHECK (jsonb_typeof(sections) = 'array' AND jsonb_array_length(sections) > 0);
