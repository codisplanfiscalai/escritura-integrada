use crate::queue::now;
use anyhow::{anyhow, ensure, Result};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use ring::{
    pbkdf2,
    rand::{SecureRandom, SystemRandom},
};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    num::NonZeroU32,
    sync::{Mutex, OnceLock},
};

pub const SCHEMA:&str="
CREATE TABLE IF NOT EXISTS local_users(login TEXT PRIMARY KEY COLLATE NOCASE,salt BLOB NOT NULL,verifier BLOB NOT NULL,admin INTEGER NOT NULL,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS local_logins(login TEXT PRIMARY KEY COLLATE NOCASE,at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts(id INTEGER PRIMARY KEY,failures INTEGER NOT NULL,until_ts INTEGER NOT NULL);
INSERT OR IGNORE INTO login_attempts VALUES(1,0,0);
CREATE TABLE IF NOT EXISTS sync_options(id INTEGER PRIMARY KEY,company_name TEXT DEFAULT '',installation TEXT DEFAULT '',analytics INTEGER DEFAULT 0,expires INTEGER DEFAULT 0,checked INTEGER DEFAULT 0,api INTEGER DEFAULT 0,webhook INTEGER DEFAULT 0,port INTEGER DEFAULT 61001,interval INTEGER DEFAULT 10,extensions TEXT DEFAULT 'xml',listener TEXT DEFAULT '');
INSERT OR IGNORE INTO sync_options(id) VALUES(1);
CREATE TABLE IF NOT EXISTS local_sources(id INTEGER PRIMARY KEY,name TEXT NOT NULL,channel TEXT NOT NULL,digest TEXT NOT NULL UNIQUE,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS captures(sha TEXT NOT NULL,source TEXT NOT NULL,received INTEGER NOT NULL,PRIMARY KEY(sha,source));
CREATE TABLE IF NOT EXISTS local_numbers(sha TEXT PRIMARY KEY REFERENCES document_archive(sha) ON DELETE CASCADE,doc TEXT NOT NULL,period TEXT NOT NULL,event INTEGER NOT NULL,details TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS local_doc_period ON local_numbers(period,doc);
CREATE INDEX IF NOT EXISTS local_doc_event ON local_numbers(doc,event);
CREATE TABLE IF NOT EXISTS archive_jobs(sha TEXT PRIMARY KEY,receipt TEXT NOT NULL,position INTEGER NOT NULL,due INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS archive_job_due ON archive_jobs(due);
CREATE TABLE IF NOT EXISTS document_archive(sha TEXT PRIMARY KEY,raw BLOB NOT NULL);
";
#[derive(Clone, Serialize, Deserialize)]
pub struct User {
    pub login: String,
    pub admin: bool,
}
#[derive(Default)]
struct Login {
    user: Option<User>,
    expires: i64,
}
fn session() -> &'static Mutex<Login> {
    static SESSION: OnceLock<Mutex<Login>> = OnceLock::new();
    SESSION.get_or_init(Default::default)
}
pub fn lock() {
    *session().lock().unwrap_or_else(|p| p.into_inner()) = Login::default();
}
pub fn current() -> Option<User> {
    let g = session().lock().ok()?;
    if g.expires <= now() {
        None
    } else {
        g.user.clone()
    }
}
pub fn guard(admin: bool) -> Result<User> {
    let user = current().ok_or_else(|| anyhow!("Sessão bloqueada. Entre com usuário e senha."))?;
    ensure!(
        !admin || user.admin,
        "Ação reservada ao administrador local"
    );
    Ok(user)
}
pub fn initialized(db: &Connection) -> Result<bool> {
    Ok(db.query_row("SELECT EXISTS(SELECT 1 FROM local_users)", [], |r| r.get(0))?)
}
pub fn state(db: &Connection) -> Result<Value> {
    Ok(json!({"initialized":initialized(db)?,"user":current()}))
}
fn iterations() -> NonZeroU32 {
    NonZeroU32::new(600_000).unwrap()
}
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
fn validate(login: &str, pass: &str) -> Result<()> {
    ensure!(
        (2..=64).contains(&login.len())
            && login
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b".-_@".contains(&c)),
        "Use de 2 a 64 caracteres no usuário"
    );
    ensure!(
        pass.chars().count() >= 10 && pass.len() <= 256,
        "Use uma senha de ao menos 10 caracteres e até 256 bytes"
    );
    Ok(())
}
fn verifier(pass: &str) -> Result<([u8; 16], [u8; 32])> {
    let salt = random::<16>()?;
    let mut out = [0; 32];
    pbkdf2::derive(
        pbkdf2::PBKDF2_HMAC_SHA256,
        iterations(),
        &salt,
        pass.as_bytes(),
        &mut out,
    );
    Ok((salt, out))
}
pub fn create(
    db: &mut Connection,
    login: &str,
    pass: &str,
    admin: bool,
    first: bool,
) -> Result<()> {
    validate(login, pass)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if first {
        ensure!(
            !initialized(&tx)? && admin,
            "Administrador inicial já configurado"
        );
    } else {
        guard(true)?;
    }
    let (salt, hash) = verifier(pass)?;
    tx.execute(
        "INSERT INTO local_users(login,salt,verifier,admin) VALUES(?,?,?,?)",
        params![login, salt, hash, admin],
    )?;
    tx.commit()?;
    Ok(())
}
pub fn authenticate(db: &mut Connection, login: &str, pass: &str) -> Result<User> {
    ensure!(
        login.len() <= 64 && pass.len() <= 256,
        "Credenciais inválidas"
    );
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let (fails, until): (i32, i64) =
        tx.query_row("SELECT failures,until_ts FROM login_attempts", [], |r| {
            Ok((r.get(0)?, r.get(1)?))
        })?;
    ensure!(
        until <= now(),
        "Aguarde alguns instantes antes de tentar novamente"
    );
    let row = tx
        .query_row(
            "SELECT login,salt,verifier,admin FROM local_users WHERE login=? AND active=1",
            [login],
            |r| {
                Ok((
                    User {
                        login: r.get(0)?,
                        admin: r.get(3)?,
                    },
                    r.get::<_, Vec<u8>>(1)?,
                    r.get::<_, Vec<u8>>(2)?,
                ))
            },
        )
        .optional()?;
    let (salt, hash) = row
        .as_ref()
        .map(|(_, s, h)| (s.as_slice(), h.as_slice()))
        .unwrap_or((&[0; 16], &[0; 32]));
    let valid = pbkdf2::verify(
        pbkdf2::PBKDF2_HMAC_SHA256,
        iterations(),
        salt,
        pass.as_bytes(),
        hash,
    )
    .is_ok();
    if !valid || row.is_none() {
        let count = if until > 0 { 1 } else { fails + 1 };
        tx.execute(
            "UPDATE login_attempts SET failures=?,until_ts=?",
            params![count, if count >= 5 { now() + 30 } else { 0 }],
        )?;
        tx.commit()?;
        anyhow::bail!("Usuário ou senha inválidos");
    }
    tx.execute("UPDATE login_attempts SET failures=0,until_ts=0", [])?;
    tx.execute(
        "INSERT INTO local_logins VALUES(?,?) ON CONFLICT(login) DO UPDATE SET at=excluded.at",
        params![login, now()],
    )?;
    tx.commit()?;
    let user = row.unwrap().0;
    *session()
        .lock()
        .map_err(|_| anyhow!("Sessão indisponível"))? = Login {
        user: Some(user.clone()),
        expires: now() + 8 * 3600,
    };
    Ok(user)
}
pub fn change_password(db: &mut Connection, old: &str, new: &str) -> Result<()> {
    let me = guard(false)?;
    authenticate(db, &me.login, old)?;
    validate(&me.login, new)?;
    let (salt, hash) = verifier(new)?;
    db.execute(
        "UPDATE local_users SET salt=?,verifier=? WHERE login=?",
        params![salt, hash, me.login],
    )?;
    Ok(())
}
pub fn users(db: &Connection) -> Result<Vec<Value>> {
    guard(true)?;
    let mut q = db.prepare("SELECT u.login,u.admin,u.active,l.at FROM local_users u LEFT JOIN local_logins l ON l.login=u.login ORDER BY u.login")?;
    let rows=q.query_map([],|r|Ok(json!({"login":r.get::<_,String>(0)?,"admin":r.get::<_,bool>(1)?,"active":r.get::<_,bool>(2)?,"last_login":r.get::<_,Option<i64>>(3)?})))?.collect::<rusqlite::Result<_>>()?;
    Ok(rows)
}
pub fn enable_user(db: &Connection, login: &str, enabled: bool) -> Result<()> {
    let me = guard(true)?;
    ensure!(
        !me.login.eq_ignore_ascii_case(login),
        "Use outro administrador para alterar sua conta"
    );
    ensure!(
        db.execute(
            "UPDATE local_users SET active=? WHERE login=?",
            params![enabled, login]
        )? == 1,
        "Usuário não encontrado"
    );
    Ok(())
}
pub fn analytics(db: &Connection) -> Result<bool> {
    Ok(db.query_row(
        "SELECT analytics=1 AND expires>? FROM sync_options",
        [now()],
        |r| r.get(0),
    )?)
}
