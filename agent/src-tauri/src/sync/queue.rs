use anyhow::{ensure, Context, Result};
use reqwest::{blocking::Client, redirect::Policy, StatusCode, Url};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
#[cfg(test)]
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::Read,
    path::PathBuf,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

#[cfg(windows)]
#[path = "windows_token.rs"]
mod windows_token;

pub const LIMIT: u64 = 8 * 1024 * 1024;
pub fn directory() -> Result<PathBuf> {
    let root = crate::storage_contract::sync_data_dir()?;
    fs::create_dir_all(&root)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&root, fs::Permissions::from_mode(0o700))?;
    }
    Ok(root)
}
pub fn open() -> Result<Connection> {
    initialize(Connection::open(directory()?.join("fila.db"))?)
}
pub(crate) fn initialize(db: Connection) -> Result<Connection> {
    db.busy_timeout(Duration::from_secs(10))?;
    db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS binding(id INTEGER PRIMARY KEY CHECK(id=1),url TEXT,company INTEGER,est TEXT,token TEXT,dirs TEXT,env TEXT);
      CREATE TABLE IF NOT EXISTS queue(sha TEXT PRIMARY KEY,name TEXT NOT NULL,raw BLOB,receipt TEXT,error TEXT,tries INTEGER DEFAULT 0,next INTEGER DEFAULT 0,delivered INTEGER);
      CREATE TABLE IF NOT EXISTS health(id INTEGER PRIMARY KEY CHECK(id=1),message TEXT NOT NULL);")?;
    db.execute_batch(crate::monitor::SCHEMA)?;
    db.execute_batch(crate::access::SCHEMA)?;
    #[cfg(windows)]
    protect_legacy_token(&db)?;
    Ok(db)
}
#[cfg(windows)]
fn protect_legacy_token(db: &Connection) -> Result<()> {
    let legacy: Option<String> = db
        .query_row(
            "SELECT token FROM binding WHERE id=1 AND token<>''",
            [],
            |row| row.get(0),
        )
        .optional()?;
    if let Some(legacy) = legacy.filter(|value| !value.starts_with(windows_token::PREFIX)) {
        let protected = windows_token::seal(&legacy)?;
        db.pragma_update(None, "secure_delete", true)?;
        db.execute(
            "UPDATE binding SET token=? WHERE id=1 AND token=?",
            params![protected, legacy],
        )?;
        db.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")?;
    }
    Ok(())
}
pub fn client() -> Result<Client> {
    let mut builder = Client::builder()
        .timeout(Duration::from_secs(40))
        .redirect(Policy::none());
    if let Some(path) = std::env::var_os("ESCRITURA_SYNC_CA_FILE") {
        builder = builder.add_root_certificate(reqwest::Certificate::from_pem(&fs::read(path)?)?);
    }
    Ok(builder.build()?)
}
#[derive(Deserialize, Serialize, Clone)]
pub struct Config {
    pub url: String,
    #[serde(default)]
    pub company: i64,
    #[serde(default)]
    pub est: String,
    #[serde(default)]
    pub token: String,
    #[serde(default)]
    pub dirs: Vec<PathBuf>,
    #[serde(skip)]
    pub env: String, // retained only for reading pre-0.3 SQLite profiles
}
#[derive(Deserialize, Serialize)]
pub struct Binding {
    pub company_id: i64,
    pub establishment: String,
    pub company_name: String,
    pub installation_id: String,
    pub local_analytics: bool,
    pub policy_ttl: i64,
}
fn endpoint(url: &str) -> String {
    let base = url.trim_end_matches('/');
    if base.ends_with("/integrations/v1/sync") {
        base.into()
    } else {
        format!("{base}/integrations/v1/sync")
    }
}
pub(crate) fn cnpj_shape(value: &str) -> bool {
    let bytes = value.as_bytes();
    bytes.len() == 14
        && bytes[..12]
            .iter()
            .all(|b| b.is_ascii_digit() || b.is_ascii_uppercase())
        && bytes[12..].iter().all(u8::is_ascii_digit)
}

fn queue_report(db: &Connection) -> Result<String> {
    let (pending, errors): (i64, i64) = db.query_row(
        "SELECT COUNT(*),COUNT(error) FROM queue WHERE receipt IS NULL",
        [],
        |row| Ok((row.get(0)?, row.get(1)?)),
    )?;
    let paused: bool = db.query_row("SELECT paused FROM runtime WHERE id=1", [], |row| {
        row.get(0)
    })?;
    Ok(serde_json::json!({"pending":pending,"errors":errors,"paused":paused}).to_string())
}

fn resolve(http: &Client, c: &Config, report: Option<String>) -> Result<Binding> {
    let mut request = http
        .get(format!("{}/binding", endpoint(&c.url)))
        .bearer_auth(&c.token);
    if let Some(report) = report {
        request = request.header("X-Escriture-Queue", report);
    }
    let response = request
        .send()
        .context("Não foi possível acessar a API do Escritura")?;
    if response.status().as_u16() == 429 {
        return Err(rejection(&response).into());
    }
    let result: Binding = response
        .error_for_status()?
        .json()
        .context("O servidor não reconhece a API do sincronizador")?;
    ensure!(
        result.company_id > 0
            && cnpj_shape(&result.establishment)
            && !result.installation_id.is_empty(),
        "Identificação inválida na resposta do Escritura"
    );
    Ok(result)
}
fn check_establishment(expected: &str, verified: &str) -> Result<()> {
    ensure!(
        expected.is_empty() || expected == verified,
        "O CNPJ autorizado pelo token difere do estabelecimento selecionado."
    );
    Ok(())
}
pub fn verify(db: &Connection, c: &mut Config) -> Result<Binding> {
    let url = Url::parse(&c.url)?;
    ensure!(
        url.scheme() == "https"
            && url.host_str().is_some()
            && url.username().is_empty()
            && url.password().is_none()
            && url.query().is_none()
            && url.fragment().is_none(),
        "Informe a URL HTTPS da API do Escritura"
    );
    c.url = endpoint(url.as_str());
    let old = load(db)?;
    if let Some(old) = &old {
        check_establishment(&c.est, &old.est)?;
        ensure!(
            endpoint(&old.url) == c.url,
            "O endereço deve corresponder à instalação que possui esta fila"
        );
        if c.token.is_empty() {
            c.token = old.token.clone();
        }
    }
    ensure!(
        !c.token.trim().is_empty(),
        "Informe o token emitido no cadastro da empresa"
    );
    let result = resolve(&client()?, c, None)?;
    check_establishment(&c.est, &result.establishment)?;
    if let Some(old) = old {
        ensure!(
            old.company == result.company_id && old.est == result.establishment,
            "O token pertence a outra empresa ou estabelecimento"
        );
    }
    Ok(result)
}
fn policy(db: &Connection, b: &Binding) -> Result<()> {
    let prior: bool = db.query_row("SELECT analytics FROM sync_options", [], |r| r.get(0))?;
    let changed=db.execute("UPDATE sync_options SET company_name=?,installation=?,analytics=?,expires=?,checked=? WHERE id=1 AND (installation='' OR installation=?)",
        params![b.company_name,b.installation_id,b.local_analytics,now()+b.policy_ttl.clamp(1,900),now(),b.installation_id])?;
    ensure!(
        changed == 1,
        "O token pertence a outra instalação; renove o token existente no Escritura"
    );
    if b.local_analytics && !prior {
        db.execute("DELETE FROM observed", [])?;
        db.execute("INSERT OR IGNORE INTO processing SELECT sha,'aguardando','',0 FROM queue WHERE receipt IS NOT NULL",[])?;
        db.execute("UPDATE processing SET due=?", [now()])?;
    }
    if !b.local_analytics {
        db.execute("DELETE FROM document_archive", [])?;
        db.execute("DELETE FROM archive_jobs", [])?;
    }
    Ok(())
}
pub fn configure(db: &mut Connection, c: Config) -> Result<()> {
    configure_for(db, c, None)
}
pub fn configure_for(db: &mut Connection, c: Config, local_company: Option<i64>) -> Result<()> {
    configure_binding(db, c, local_company, false)
}

#[cfg(windows)]
pub fn configure_installation(db: &mut Connection, c: Config) -> Result<()> {
    configure_binding(db, c, None, true)
}

fn configure_binding(
    db: &mut Connection,
    mut c: Config,
    local_company: Option<i64>,
    fresh_only: bool,
) -> Result<()> {
    c.dirs = validate_dirs(&c.dirs)?;
    let b = verify(db, &mut c)?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if let Some(old) = load(&tx)? {
        ensure!(
            !fresh_only,
            "A instalação já possui um vínculo. Use Configurações."
        );
        ensure!(
            old.company == b.company_id
                && old.est == b.establishment
                && endpoint(&old.url) == c.url,
            "A fila pertence a outra instalação"
        );
    }
    #[cfg(windows)]
    let stored_token = windows_token::seal(&c.token)?;
    #[cfg(not(windows))]
    let stored_token = c.token;
    tx.execute("INSERT INTO binding VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET url=excluded.url,token=excluded.token,dirs=excluded.dirs,env=excluded.env",
        params![c.url,b.company_id,b.establishment,stored_token,serde_json::to_string(&c.dirs)?,"documental"])?;
    policy(&tx, &b)?;
    tx.execute(
        "UPDATE runtime SET net='',net_until=0,contact=? WHERE net!='limite'",
        [now()],
    )?;
    if let Some(id) = local_company {
        let (_, current) = crate::identity::settings_company(id)?;
        check_establishment(&current, &b.establishment)?;
    } else {
        crate::identity::connect_company(&b.establishment, &b.company_name)?;
    }
    tx.commit()?;
    Ok(())
}
fn refresh_policy(db: &Connection, http: &Client, c: &Config) -> Result<()> {
    let limited: bool = db.query_row(
        "SELECT net='limite' AND net_until>? FROM runtime",
        [now()],
        |r| r.get(0),
    )?;
    if limited {
        return Ok(());
    }
    let due: bool = db.query_row(
        "SELECT checked<=? FROM sync_options WHERE id=1",
        [now() - 120],
        |r| r.get(0),
    )?;
    if !due {
        return Ok(());
    }
    db.execute("UPDATE sync_options SET checked=?", [now()])?;
    match resolve(http, c, Some(queue_report(db)?)) {
        Ok(b) if b.company_id == c.company && b.establishment == c.est => {
            let tx = db.unchecked_transaction()?;
            policy(&tx, &b)?;
            tx.commit()?;
        }
        Err(e)
            if e.downcast_ref::<reqwest::Error>()
                .and_then(|e| e.status())
                .is_some_and(|s| matches!(s.as_u16(), 401 | 403)) =>
        {
            let tx = db.unchecked_transaction()?;
            tx.execute("UPDATE sync_options SET analytics=0,expires=0", [])?;
            tx.execute("DELETE FROM document_archive", [])?;
            tx.execute("DELETE FROM archive_jobs", [])?;
            tx.commit()?;
        }
        Err(e) if e.downcast_ref::<Rejection>().is_some_and(|r| r.code == 429) => {
            let wait = e.downcast_ref::<Rejection>().unwrap().delay;
            db.execute(
                "UPDATE runtime SET net='limite',net_until=?",
                [now().saturating_add(wait)],
            )?;
        }
        _ => {}
    }
    Ok(())
}
pub fn validate_dirs(paths: &[PathBuf]) -> Result<Vec<PathBuf>> {
    let mut dirs = Vec::new();
    for path in paths {
        let p = path
            .canonicalize()
            .with_context(|| format!("Não foi possível acessar {}", path.display()))?;
        ensure!(p.is_dir(), "Pasta inválida: {}", p.display());
        if !dirs.contains(&p) {
            dirs.push(p)
        }
    }
    Ok(dirs)
}
pub fn load(db: &Connection) -> Result<Option<Config>> {
    let r = db
        .query_row(
            "SELECT url,company,est,token,dirs,env FROM binding",
            [],
            |r| {
                Ok((
                    r.get(0)?,
                    r.get(1)?,
                    r.get(2)?,
                    r.get(3)?,
                    r.get::<_, String>(4)?,
                    r.get(5)?,
                ))
            },
        )
        .optional()?;
    r.map(|(url, company, est, token, s, env)| {
        #[cfg(windows)]
        let token = windows_token::open(token)?;
        Ok(Config {
            url,
            company,
            est,
            token,
            dirs: serde_json::from_str(&s)?,
            env,
        })
    })
    .transpose()
}
pub fn now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs() as i64
}
#[derive(Deserialize)]
struct Receipt {
    protocol: String,
    sha256: String,
    company_id: i64,
    establishment: String,
}
#[derive(Debug)]
struct Rejection {
    code: u16,
    delay: i64,
}
impl std::fmt::Display for Rejection {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let why = match self.code {
            401 | 403 => "Confira a credencial e a autorização da empresa",
            429 => "O servidor pediu uma pausa antes da próxima tentativa",
            413 => "Arquivo maior que o limite do servidor",
            400 | 422 => "O servidor recusou os dados enviados",
            _ => "Falha ao enviar o documento",
        };
        write!(f, "HTTP {} · {}", self.code, why)
    }
}
impl std::error::Error for Rejection {}
fn rejection(r: &reqwest::blocking::Response) -> Rejection {
    let delay = r
        .headers()
        .get(reqwest::header::RETRY_AFTER)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| {
            v.parse::<i64>().ok().or_else(|| {
                httpdate::parse_http_date(v)
                    .ok()?
                    .duration_since(SystemTime::now())
                    .ok()
                    .map(|d| d.as_secs().min(i64::MAX as u64) as i64)
            })
        })
        .unwrap_or(60)
        .max(1);
    Rejection {
        code: r.status().as_u16(),
        delay,
    }
}
fn send(http: &Client, c: &Config, name: &str, sha: &str, raw: Vec<u8>) -> Result<String> {
    let r = http
        .post(format!("{}/files", endpoint(&c.url)))
        .query(&[("filename", name)])
        .bearer_auth(&c.token)
        .body(raw)
        .send()
        .context("Sem resposta do Escritura")?;
    if r.status() != StatusCode::ACCEPTED {
        return Err(rejection(&r).into());
    }
    let receipt: Receipt = r.json()?;
    ensure!(
        receipt.protocol.len() == 32
            && receipt.protocol.bytes().all(|b| b.is_ascii_hexdigit())
            && receipt.sha256 == sha
            && receipt.company_id == c.company
            && receipt.establishment == c.est,
        "Recibo incompatível"
    );
    Ok(receipt.protocol)
}
pub fn dispatch(db: &Connection, http: &Client, c: &Config) -> Result<bool> {
    let row=db.query_row("SELECT sha,name,raw,tries FROM queue WHERE receipt IS NULL AND NOT EXISTS(SELECT 1 FROM file_holds WHERE file_holds.sha=queue.sha) AND next<=? ORDER BY next,rowid LIMIT 1",[now()],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get(2)?,r.get::<_,u32>(3)?))).optional()?;
    let Some((sha, name, raw, tries)) = row else {
        return Ok(false);
    };
    let outcome = send(http, c, &name, &sha, raw);
    let tx = db.unchecked_transaction()?;
    match outcome {
        Ok(key) => {
            tx.execute(
                "INSERT OR IGNORE INTO processing VALUES(?,'aguardando','',?)",
                params![sha, now() + 3],
            )?;
            tx.execute(
                "UPDATE runtime SET contact=?,net='online',net_until=0",
                [now()],
            )?;
            tx.execute("UPDATE queue SET raw=NULL,receipt=?,error=NULL,delivered=? WHERE sha=? AND receipt IS NULL",params![key,now(),sha])?;
        }
        Err(e) => {
            let delay = 5_i64 << tries.min(8);
            let rejected = e.downcast_ref::<Rejection>();
            let mut next = now() + delay;
            if let Some(r) = rejected {
                let (net, until) = match r.code {
                    401 | 403 => ("credencial", now() + 300),
                    429 => {
                        next = now().saturating_add(r.delay);
                        ("limite", next)
                    }
                    408 | 500..=599 => ("indisponivel", next),
                    _ => {
                        tx.execute(
                            "INSERT OR REPLACE INTO file_holds VALUES(?,?)",
                            params![sha, r.to_string()],
                        )?;
                        ("online", 0)
                    }
                };
                tx.execute(
                    "UPDATE runtime SET contact=?,net=?,net_until=?",
                    params![now(), net, until],
                )?;
            } else {
                tx.execute("UPDATE runtime SET net='sem_resposta',net_until=?", [next])?;
            }
            tx.execute(
                "UPDATE queue SET tries=tries+1,error=?,next=? WHERE sha=? AND receipt IS NULL",
                params![e.to_string(), next, sha],
            )?;
        }
    }
    tx.commit()?;
    Ok(true)
}
fn allowed(db: &Connection) -> Result<bool> {
    Ok(db.query_row(
        "SELECT paused=0 AND net_until<=? FROM runtime",
        [now()],
        |r| r.get(0),
    )?)
}
fn refresh_receipt(db: &Connection, http: &Client, c: &Config) -> Result<()> {
    let item:Option<(String,String)>=db.query_row("SELECT p.sha,q.receipt FROM processing p JOIN queue q ON q.sha=p.sha WHERE p.due>0 AND p.due<=? ORDER BY due LIMIT 1",[now()],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    let Some((sha, key)) = item else {
        return Ok(());
    };
    db.execute(
        "UPDATE processing SET due=? WHERE sha=?",
        params![now() + 60, sha],
    )?;
    let response = http
        .get(format!("{}/receipts/{}", endpoint(&c.url), key))
        .bearer_auth(&c.token)
        .send()?;
    if !response.status().is_success() {
        let r = rejection(&response);
        let (net, delay) = match r.code {
            401 | 403 => ("credencial", 300),
            429 => ("limite", r.delay),
            408 | 500..=599 => ("indisponivel", 60),
            _ => ("online", 0),
        };
        db.execute(
            "UPDATE runtime SET net=?,net_until=?,contact=?",
            params![
                net,
                if delay > 0 {
                    now().saturating_add(delay)
                } else {
                    0
                },
                now()
            ],
        )?;
        return Ok(());
    }
    let report: serde_json::Value = response.json()?;
    ensure!(
        report["protocol"].as_str() == Some(&key)
            && report["sha"].as_str() == Some(&sha)
            && report["establishment"].as_str() == Some(&c.est)
            && report["company_id"].as_i64() == Some(c.company),
        "Resposta de processamento incompatível"
    );
    db.execute(
        "UPDATE runtime SET contact=?, net='online', net_until=0",
        [now()],
    )?;
    let files = report["files"].as_array().map(Vec::as_slice).unwrap_or(&[]);
    let file = if files.len() == 1 {
        files.first()
    } else {
        None
    };
    let state = file
        .and_then(|f| f["state"].as_str())
        .or(report["state"].as_str())
        .unwrap_or("aguardando");
    let detail = file
        .and_then(|f| f["detail"].as_str())
        .or(report["detail"].as_str())
        .unwrap_or("");
    let due = match state {
        "disponivel" | "evento" | "concluido" | "revisao" | "parcial" => 0,
        "aguardando_xml" => now() + 3600,
        _ => now() + 30,
    };
    let tx = db.unchecked_transaction()?;
    // O recibo descreve cada membro mesmo depois de liberar os bytes de transporte.
    tx.execute("DELETE FROM receipt_members WHERE parent=?", [&sha])?;
    for file in files {
        if let (Some(position), Some(name), Some(hash)) = (
            file["position"].as_u64(),
            file["filename"].as_str(),
            file["sha"].as_str(),
        ) {
            tx.execute("INSERT INTO receipt_members(parent,position,name,sha,layout,state) VALUES(?,?,?,?,?,?)",
                params![sha, position, name, hash, file["layout"].as_str().unwrap_or(""), file["state"].as_str().unwrap_or("")])?;
            if let Some(period) = file["competence"]
                .as_str()
                .filter(|value| crate::documents::month(value))
            {
                tx.execute(
                    "INSERT OR IGNORE INTO file_competence VALUES(?,?)",
                    params![sha, period],
                )?;
            }
        }
    }
    if crate::access::analytics(&tx)? {
        for f in files {
            if !matches!(f["state"].as_str(), Some("disponivel" | "evento"))
                || f["doc"].as_str().unwrap_or("").is_empty()
            {
                continue;
            }
            if let (Some(hash), Some(pos)) = (f["sha"].as_str(), f["position"].as_u64()) {
                tx.execute("INSERT OR IGNORE INTO archive_jobs SELECT ?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM document_archive WHERE sha=?)",params![hash,key,pos,now(),hash])?;
            }
        }
    }
    tx.execute(
        "UPDATE processing SET state=?,detail=?,due=? WHERE sha=?",
        params![
            state,
            detail.chars().take(450).collect::<String>(),
            due,
            sha
        ],
    )?;
    if state == "disponivel" {
        // O receptor já pode ter vinculado o cancelamento ao XML que acaba de ficar disponível.
        tx.execute(
            "UPDATE processing SET due=?1 WHERE state='aguardando_xml' AND sha IN (
                SELECT event.sha FROM metadata AS doc JOIN metadata AS event ON event.doc=doc.doc
                WHERE doc.sha=?2 AND doc.doc<>'' AND event.sha<>doc.sha
            )",
            params![now(), sha],
        )?;
    }
    tx.commit()?;
    Ok(())
}
fn archive_next(db: &Connection, http: &Client, c: &Config) -> Result<()> {
    use sha2::{Digest, Sha256};
    if !crate::access::analytics(db)? {
        return Ok(());
    }
    let job: Option<(String, String, u32)> = db
        .query_row(
            "SELECT sha,receipt,position FROM archive_jobs WHERE due<=? ORDER BY due LIMIT 1",
            [now()],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()?;
    let Some((hash, key, pos)) = job else {
        return Ok(());
    };
    db.execute(
        "UPDATE archive_jobs SET due=? WHERE sha=?",
        params![now() + 300, hash],
    )?;
    let r = http
        .get(format!("{}/receipts/{key}/files/{pos}", endpoint(&c.url)))
        .bearer_auth(&c.token)
        .send()?;
    if !r.status().is_success() {
        let e = rejection(&r);
        if e.code == 429 {
            let until = now().saturating_add(e.delay);
            db.execute("UPDATE runtime SET net='limite',net_until=?", [until])?;
        }
        return Ok(());
    }
    let mut raw = Vec::new();
    r.take(LIMIT + 1).read_to_end(&mut raw)?;
    ensure!(
        raw.len() as u64 <= LIMIT && format!("{:x}", Sha256::digest(&raw)) == hash,
        "Original incompatível com o protocolo"
    );
    let tx = db.unchecked_transaction()?;
    if crate::access::analytics(&tx)? {
        crate::documents::archive(&tx, &hash, &raw)?;
    }
    tx.execute("DELETE FROM archive_jobs WHERE sha=?", [hash])?;
    tx.commit()?;
    Ok(())
}
pub fn cycle(db: &Connection, http: &Client) -> Result<()> {
    if let Some(c) = load(db)? {
        refresh_policy(db, http, &c)?;
        let (paused, recursive): (bool, bool) =
            db.query_row("SELECT paused,recursive FROM runtime", [], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })?;
        if paused {
            return Ok(());
        }
        for d in &c.dirs {
            crate::monitor::scan(db, d, recursive)?;
        }
        db.execute("UPDATE runtime SET scanned=?", [now()])?;
        for _ in 0..8 {
            if !allowed(db)? || !dispatch(db, http, &c)? {
                break;
            }
        }
        if allowed(db)? {
            refresh_receipt(db, http, &c)?;
            if allowed(db)? {
                archive_next(db, http, &c)?;
            }
        }
    }
    Ok(())
}
pub use crate::operations::status;
#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        io::{Read, Write},
        net::TcpListener,
        thread,
    };
    #[test]
    fn status_counts_only_items_still_waiting_for_a_receipt() {
        let db = initialize(Connection::open_in_memory().unwrap()).unwrap();
        db.execute_batch(
            "INSERT INTO queue(sha,name) VALUES('one','a.xml');
                          INSERT INTO queue(sha,name,error) VALUES('two','b.xml','offline');
                          INSERT INTO queue(sha,name,receipt) VALUES('three','c.xml','delivered');
                          UPDATE runtime SET paused=1;",
        )
        .unwrap();
        let report: serde_json::Value = serde_json::from_str(&queue_report(&db).unwrap()).unwrap();
        assert_eq!(
            report,
            serde_json::json!({"pending":2,"errors":1,"paused":true})
        );
    }
    #[test]
    fn monitor_accepts_canonical_alphanumeric_establishments() {
        assert!(cnpj_shape("AB123456000156"));
        assert!(cnpj_shape("11222333000181"));
        assert!(!cnpj_shape("AB1234560001AB"));
        assert!(!cnpj_shape("AB12/456000156"));
    }
    #[test]
    fn expected_establishment_comes_from_company_registration() {
        assert!(check_establishment("11222333000181", "11222333000262").is_err());
        assert!(check_establishment("11222333000181", "11222333000181").is_ok());
        assert!(check_establishment("", "11222333000181").is_ok());
    }
    #[test]
    fn available_xml_wakes_its_pending_event() {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(
            "CREATE TABLE queue(sha TEXT PRIMARY KEY,receipt TEXT,next INTEGER,delivered INTEGER);",
        )
        .unwrap();
        db.execute_batch(crate::monitor::SCHEMA).unwrap();
        db.execute_batch(crate::access::SCHEMA).unwrap();
        let protocol = "a".repeat(32);
        db.execute(
            "INSERT INTO queue(sha,receipt) VALUES('doc',?)",
            [&protocol],
        )
        .unwrap();
        for (sha, key) in [("doc", "key1"), ("event", "key1"), ("other", "key2")] {
            db.execute(
                "INSERT INTO metadata VALUES(?, 'XML', ?, '/fixture', 1, 1)",
                params![sha, key],
            )
            .unwrap();
        }
        db.execute("INSERT INTO processing VALUES('doc','aguardando','',1)", [])
            .unwrap();
        let later = now() + 3600;
        db.execute("INSERT INTO processing VALUES('event','aguardando_xml','',?1),('other','aguardando_xml','',?1)",[later]).unwrap();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let cfg = Config {
            url: format!("http://{}", listener.local_addr().unwrap()),
            company: 4,
            est: "12345678000195".into(),
            token: "fixture".into(),
            env: "beta-producao".into(),
            dirs: vec![],
        };
        let report=serde_json::json!({"protocol":protocol,"sha":"doc","company_id":4,"establishment":cfg.est,"env":cfg.env,"files":[{"state":"disponivel"}]}).to_string();
        let server = thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let mut request = [0; 2048];
            assert!(socket.read(&mut request).unwrap() > 0);
            write!(
                socket,
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                report.len(),
                report
            )
            .unwrap();
        });
        refresh_receipt(&db, &client().unwrap(), &cfg).unwrap();
        server.join().unwrap();
        let due = |sha| {
            db.query_row("SELECT due FROM processing WHERE sha=?", [sha], |r| {
                r.get::<_, i64>(0)
            })
            .unwrap()
        };
        assert_eq!(due("doc"), 0);
        assert!(due("event") <= now());
        assert_eq!(due("other"), later);
    }
    #[test]
    fn lost_receipt_replays_the_identical_body_and_key() {
        use std::collections::HashSet;
        use std::io::{BufRead, BufReader};
        let raw = b"<NFe>fixture</NFe>";
        let sha = format!("{:x}", Sha256::digest(raw));
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT,error TEXT,tries INTEGER DEFAULT 0,next INTEGER DEFAULT 0,delivered INTEGER);").unwrap();
        db.execute_batch(crate::monitor::SCHEMA).unwrap();
        db.execute_batch(crate::access::SCHEMA).unwrap();
        db.execute(
            "INSERT INTO queue(sha,name,raw) VALUES(?,'nota.xml',?)",
            params![sha, raw.as_slice()],
        )
        .unwrap();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let cfg = Config {
            url: format!("http://{}", listener.local_addr().unwrap()),
            company: 4,
            est: "12345678000195".into(),
            token: "fixture".into(),
            env: "beta-producao".into(),
            dirs: vec![],
        };
        let response=serde_json::json!({"protocol":"b".repeat(32),"sha256":sha,"env":cfg.env,"establishment":cfg.est,"company_id":4}).to_string();
        let server = thread::spawn(move || {
            let mut entries = HashSet::new();
            for attempt in 0..2 {
                let (mut socket, _) = listener.accept().unwrap();
                let mut reader = BufReader::new(&mut socket);
                let mut length = 0;
                loop {
                    let mut line = String::new();
                    reader.read_line(&mut line).unwrap();
                    if line == "\r\n" {
                        break;
                    }
                    if let Some((key, value)) = line.split_once(':') {
                        if key.eq_ignore_ascii_case("content-length") {
                            length = value.trim().parse().unwrap();
                        }
                    }
                }
                let mut body = vec![0; length];
                reader.read_exact(&mut body).unwrap();
                assert_eq!(body, raw);
                entries.insert(format!("{:x}", Sha256::digest(&body)));
                if attempt == 1 {
                    write!(socket,"HTTP/1.1 202 Accepted\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",response.len(),response).unwrap();
                }
            }
            entries.len()
        });
        let http = client().unwrap();
        dispatch(&db, &http, &cfg).unwrap();
        assert!(db
            .query_row(
                "SELECT raw IS NOT NULL AND receipt IS NULL FROM queue",
                [],
                |r| r.get::<_, bool>(0)
            )
            .unwrap());
        db.execute("UPDATE queue SET next=0", []).unwrap();
        dispatch(&db, &http, &cfg).unwrap();
        assert_eq!(server.join().unwrap(), 1);
        assert!(db
            .query_row(
                "SELECT raw IS NULL AND receipt IS NOT NULL AND tries=1 FROM queue",
                [],
                |r| r.get::<_, bool>(0)
            )
            .unwrap());
    }
    #[test]
    fn reconnect_after_restart_requires_matching_receipt() {
        let path = std::env::temp_dir().join(format!("escritura-test-{}.db", std::process::id()));
        let _ = fs::remove_file(&path);
        let raw = b"<synthetic/>";
        let sha = format!("{:x}", Sha256::digest(raw));
        let db = Connection::open(&path).unwrap();
        db.execute_batch("CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT,error TEXT,tries INTEGER DEFAULT 0,next INTEGER DEFAULT 0,delivered INTEGER)").unwrap();
        db.execute_batch(crate::monitor::SCHEMA).unwrap();
        db.execute_batch(crate::access::SCHEMA).unwrap();
        db.execute(
            "INSERT INTO queue(sha,name,raw) VALUES(?,'nota.xml',?)",
            params![sha, raw.as_slice()],
        )
        .unwrap();
        let mut cfg = Config {
            url: "http://127.0.0.1:1".into(),
            company: 7,
            est: "12345678000195".into(),
            env: "beta-producao".into(),
            token: "synthetic".into(),
            dirs: vec![],
        };
        let http = client().unwrap();
        assert!(dispatch(&db, &http, &cfg).unwrap());
        drop(db);
        let db = Connection::open(&path).unwrap();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        cfg.url = format!("http://{}", listener.local_addr().unwrap());
        let reply=serde_json::json!({"protocol":"a".repeat(32),"env":cfg.env,"establishment":cfg.est,"company_id":7,"sha256":sha}).to_string();
        let t = thread::spawn(move || {
            for body in [reply.replace(&sha, "wrong"), reply] {
                let (mut s, _) = listener.accept().unwrap();
                let mut b = [0; 8192];
                let _ = s.read(&mut b).unwrap();
                write!(s,"HTTP/1.1 202 Accepted\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
            }
        });
        for expected in [true, false] {
            db.execute("UPDATE queue SET next=0", []).unwrap();
            dispatch(&db, &http, &cfg).unwrap();
            assert_eq!(
                db.query_row("SELECT raw IS NOT NULL FROM queue", [], |r| r
                    .get::<_, bool>(0))
                    .unwrap(),
                expected
            );
        }
        assert!(!dispatch(&db, &http, &cfg).unwrap());
        t.join().unwrap();
        drop(db);
        fs::remove_file(path).unwrap();
    }
}
