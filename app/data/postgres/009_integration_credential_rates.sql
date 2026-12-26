CREATE TABLE IF NOT EXISTS integration_credential_rates (
    credential_id TEXT PRIMARY KEY REFERENCES integration_credentials(id) ON DELETE CASCADE,
    per_minute BIGINT NOT NULL CHECK (per_minute > 0)
);
