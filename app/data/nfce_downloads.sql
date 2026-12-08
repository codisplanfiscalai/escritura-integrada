CREATE TABLE IF NOT EXISTS monitor_runtime (
 credential TEXT PRIMARY KEY REFERENCES sync_installations(credential) ON DELETE CASCADE,
 report TEXT NOT NULL, seen BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS nfce_download_batches (
 id TEXT PRIMARY KEY, company_id BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
 establishment TEXT NOT NULL, period TEXT NOT NULL, requested_installation_id TEXT NOT NULL,
 requested_by BIGINT NOT NULL REFERENCES users(id), idempotency_key TEXT NOT NULL, request_hash TEXT NOT NULL,
 selection TEXT NOT NULL, control TEXT NOT NULL CHECK(control IN ('active','paused','canceled')),
 version BIGINT NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT,
 UNIQUE(company_id,idempotency_key), UNIQUE(company_id,establishment,id)
);
CREATE INDEX IF NOT EXISTS nfce_batch_period ON nfce_download_batches(company_id,period,id);
CREATE TABLE IF NOT EXISTS nfce_download_tasks (
 id TEXT PRIMARY KEY, company_id BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
 establishment TEXT NOT NULL, provider TEXT NOT NULL DEFAULT 'nfce_ba_svrs', environment TEXT NOT NULL DEFAULT 'production',
 access_key TEXT NOT NULL, period TEXT NOT NULL, installation TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','leased','downloading','downloaded','awaiting_receipt','waiting_retry','awaiting_interaction','blocked','available','not_found','failed','canceled')),
 generation BIGINT NOT NULL DEFAULT 0, attempts_cycle BIGINT NOT NULL DEFAULT 0,
 next_at BIGINT NOT NULL DEFAULT 0, expires BIGINT NOT NULL DEFAULT 0, worker TEXT, lease_hash TEXT,
 error TEXT, sha TEXT, protocol TEXT, archive_id BIGINT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(company_id,establishment,provider,environment,access_key), UNIQUE(company_id,establishment,id)
);
CREATE INDEX IF NOT EXISTS nfce_claim_due ON nfce_download_tasks(company_id,establishment,installation,state,next_at,expires,id);
CREATE INDEX IF NOT EXISTS nfce_pending_receipt ON nfce_download_tasks(state,updated_at,id);
CREATE TABLE IF NOT EXISTS nfce_download_batch_items (
 company_id BIGINT NOT NULL, establishment TEXT NOT NULL, batch_id TEXT NOT NULL, task_id TEXT NOT NULL,
 position BIGINT NOT NULL, result TEXT NOT NULL CHECK(result IN ('pending','available','already_available','failed','canceled')),
 effective_installation_id TEXT NOT NULL, origin TEXT NOT NULL, sha TEXT, protocol TEXT, archive_id BIGINT, reason TEXT, completed_at TEXT,
 PRIMARY KEY(batch_id,task_id), UNIQUE(batch_id,position),
 FOREIGN KEY(company_id,establishment,batch_id) REFERENCES nfce_download_batches(company_id,establishment,id) ON DELETE CASCADE,
 FOREIGN KEY(company_id,establishment,task_id) REFERENCES nfce_download_tasks(company_id,establishment,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS nfce_item_task ON nfce_download_batch_items(task_id,result,batch_id);
CREATE TABLE IF NOT EXISTS nfce_download_attempts (
 company_id BIGINT NOT NULL, establishment TEXT NOT NULL, task_id TEXT NOT NULL, generation BIGINT NOT NULL,
 credential TEXT NOT NULL, worker TEXT NOT NULL, lease_hash TEXT NOT NULL, expires BIGINT NOT NULL,
 started_at TEXT NOT NULL, finished_at TEXT, outcome TEXT, error TEXT, sha TEXT, protocol TEXT,
 PRIMARY KEY(task_id,generation),
 FOREIGN KEY(company_id,establishment,task_id) REFERENCES nfce_download_tasks(company_id,establishment,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS nfce_download_exports (
 id TEXT PRIMARY KEY, company_id BIGINT NOT NULL, establishment TEXT NOT NULL, batch_id TEXT NOT NULL,
 manifest TEXT NOT NULL, parts TEXT NOT NULL, created_at TEXT NOT NULL, expires BIGINT NOT NULL,
 FOREIGN KEY(company_id,establishment,batch_id) REFERENCES nfce_download_batches(company_id,establishment,id) ON DELETE CASCADE
);
