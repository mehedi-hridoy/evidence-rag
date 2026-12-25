-- Optional Google login on the public demo (ADR-0069 decisions 8 and 9). A row: this browser's
-- secret (hashed) stands for that account until it expires. No name, email or picture anywhere.
CREATE TABLE logins (
    visitor TEXT PRIMARY KEY CONSTRAINT ck_logins_visitor CHECK (visitor ~ '^v:[0-9a-f]{64}$'),
    account TEXT NOT NULL CONSTRAINT ck_logins_account CHECK (account ~ '^g:[0-9a-f]{64}$'),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_logins_account ON logins (account);
