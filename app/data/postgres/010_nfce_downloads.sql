ALTER TABLE intake_batches ADD COLUMN channel TEXT NOT NULL DEFAULT 'standard' CHECK(channel IN ('standard','nfce_ba_svrs'));
ALTER TABLE intake_batches DROP CONSTRAINT intake_batches_company_id_credential_establishment_env_sha_key;
ALTER TABLE intake_batches ADD UNIQUE(company_id,credential,establishment,env,channel,sha);
