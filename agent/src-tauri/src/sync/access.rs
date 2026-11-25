use anyhow::{anyhow, Result};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use ring::rand::{SecureRandom, SystemRandom};
use rusqlite::Connection;
use crate::queue::now;
pub const SCHEMA:&str="
CREATE TABLE IF NOT EXISTS sync_options(id INTEGER PRIMARY KEY,company_name TEXT DEFAULT '',installation TEXT DEFAULT '',analytics INTEGER DEFAULT 0,expires INTEGER DEFAULT 0,checked INTEGER DEFAULT 0,api INTEGER DEFAULT 0,webhook INTEGER DEFAULT 0,port INTEGER DEFAULT 61001,interval INTEGER DEFAULT 10,extensions TEXT DEFAULT 'xml',listener TEXT DEFAULT '');
INSERT OR IGNORE INTO sync_options(id) VALUES(1);
CREATE TABLE IF NOT EXISTS local_sources(id INTEGER PRIMARY KEY,name TEXT NOT NULL,channel TEXT NOT NULL,digest TEXT NOT NULL UNIQUE,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS receipt_members(parent TEXT NOT NULL REFERENCES queue(sha) ON DELETE CASCADE,position INTEGER NOT NULL,name TEXT NOT NULL,sha TEXT NOT NULL,layout TEXT NOT NULL,state TEXT NOT NULL,PRIMARY KEY(parent,position));
CREATE TABLE IF NOT EXISTS file_competence(sha TEXT NOT NULL REFERENCES queue(sha) ON DELETE CASCADE,period TEXT NOT NULL,PRIMARY KEY(sha,period));
CREATE INDEX IF NOT EXISTS file_competence_period ON file_competence(period,sha);
CREATE TABLE IF NOT EXISTS captures(sha TEXT NOT NULL,source TEXT NOT NULL,received INTEGER NOT NULL,PRIMARY KEY(sha,source));
CREATE TABLE IF NOT EXISTS local_numbers(sha TEXT PRIMARY KEY REFERENCES document_archive(sha) ON DELETE CASCADE,doc TEXT NOT NULL,period TEXT NOT NULL,event INTEGER NOT NULL,details TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS local_doc_period ON local_numbers(period,doc);
CREATE INDEX IF NOT EXISTS local_doc_event ON local_numbers(doc,event);
CREATE TABLE IF NOT EXISTS archive_jobs(sha TEXT PRIMARY KEY,receipt TEXT NOT NULL,position INTEGER NOT NULL,due INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS archive_job_due ON archive_jobs(due);
CREATE TABLE IF NOT EXISTS document_archive(sha TEXT PRIMARY KEY,raw BLOB NOT NULL);
";
fn random<const N: usize>() -> Result<[u8; N]> {
    let mut b = [0; N];
    SystemRandom::new()
        .fill(&mut b)
        .map_err(|_| anyhow!("Gerador aleatório indisponível"))?;
    Ok(b)
}
pub fn token() -> Result<String> {
    Ok(URL_SAFE_NO_PAD.encode(random::<32>()?))
}
pub fn analytics(db: &Connection) -> Result<bool> {
    Ok(db.query_row(
        "SELECT analytics=1 AND expires>? FROM sync_options",
        [now()],
        |r| r.get(0),
    )?)
}
