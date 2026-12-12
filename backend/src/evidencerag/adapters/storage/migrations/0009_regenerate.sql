-- Regenerate (CHAT-6): a message keeps every generation; an Idempotency-Key on a regenerate
-- is stored on the new generation. The shown generation stays messages.active_generation_id.

ALTER TABLE generations ADD COLUMN idempotency_key TEXT;
CREATE UNIQUE INDEX uq_generations_idempotency
    ON generations (message_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
