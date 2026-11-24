
CREATE TABLE IF NOT EXISTS sync_installations (
 credential TEXT PRIMARY KEY REFERENCES integration_credentials(id) ON DELETE CASCADE,
 name TEXT NOT NULL, tax_id TEXT NOT NULL, analytics INTEGER NOT NULL DEFAULT 0,
 last_seen BIGINT NOT NULL DEFAULT 0);
