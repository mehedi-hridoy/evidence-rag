-- True: documents of a test set (ADR-0058). The app does not offer them for chat or upload.
ALTER TABLE collections ADD COLUMN test_data BOOLEAN NOT NULL DEFAULT false;
UPDATE collections c SET test_data = true
WHERE EXISTS (
    SELECT 1 FROM runs r JOIN index_builds b ON b.id = r.build_id WHERE b.collection_id = c.id
);
