CREATE TABLE IF NOT EXISTS monitor_settings (
 credential TEXT PRIMARY KEY REFERENCES sync_installations(credential) ON DELETE CASCADE,
 version INTEGER NOT NULL, policy TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monitor_computers (
 credential TEXT PRIMARY KEY REFERENCES sync_installations(credential) ON DELETE CASCADE,
 folders TEXT NOT NULL);
