CREATE TABLE IF NOT EXISTS intake_batches(
 protocol TEXT PRIMARY KEY, company_id BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
 credential TEXT NOT NULL, establishment TEXT NOT NULL, env TEXT NOT NULL, origin TEXT NOT NULL,
 created TEXT NOT NULL, sha TEXT NOT NULL, raw BYTEA NOT NULL, filename TEXT NOT NULL,
 state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
 UNIQUE(company_id,credential,establishment,env,sha));
CREATE TABLE IF NOT EXISTS intake_files(
 protocol TEXT NOT NULL REFERENCES intake_batches(protocol) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED, position BIGINT NOT NULL,
 filename TEXT NOT NULL, sha TEXT NOT NULL, raw BYTEA NOT NULL, layout TEXT NOT NULL, version TEXT NOT NULL,
 state TEXT NOT NULL, detail TEXT NOT NULL, competence TEXT NOT NULL, doc TEXT NOT NULL,
 PRIMARY KEY(protocol,position));
CREATE INDEX IF NOT EXISTS intake_pending ON intake_batches(state,created);

CREATE TABLE IF NOT EXISTS intake_models(
 family TEXT NOT NULL, revision BIGINT NOT NULL, template_id BIGINT NOT NULL REFERENCES templates(id),
 start_date TEXT NOT NULL, model TEXT NOT NULL, PRIMARY KEY(family,revision));
CREATE TABLE IF NOT EXISTS intake_assignments(
 company_id BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED, family TEXT NOT NULL,
 revision BIGINT NOT NULL, start_date TEXT NOT NULL, PRIMARY KEY(company_id,start_date),
 FOREIGN KEY(family,revision) REFERENCES intake_models(family,revision));
CREATE TABLE IF NOT EXISTS intake_evaluations(
 company_id BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED, env TEXT NOT NULL, sha TEXT NOT NULL,
 created TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(company_id,env,sha));
CREATE TABLE IF NOT EXISTS intake_layouts(
 company_id BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED, signature TEXT NOT NULL, version TEXT NOT NULL, delimiter TEXT NOT NULL, columns_json TEXT NOT NULL,
 PRIMARY KEY(company_id,signature,version));
