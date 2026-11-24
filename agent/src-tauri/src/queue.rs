use anyhow::{ensure, Context, Result};
use reqwest::{blocking::Client, redirect::Policy, StatusCode, Url};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
#[cfg(test)]
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::PathBuf,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

pub const LIMIT: u64 = 8 * 1024 * 1024;
pub fn directory() -> Result<PathBuf> {
    let root = if let Some(profile) = std::env::var_os("ESCRITURA_SYNC_DATA_DIR") {
        let path = PathBuf::from(profile);
        ensure!(path.is_absolute(), "O perfil local exige caminho absoluto");
        path
    } else {
        dirs::data_local_dir()
            .context("Pasta do usuário indisponível")?
            .join("EscrituraSync")
    };
    fs::create_dir_all(&root)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&root, fs::Permissions::from_mode(0o700))?;
    }
    Ok(root)
}
pub fn open() -> Result<Connection> {
    let db = Connection::open(directory()?.join("fila.db"))?;
    db.busy_timeout(Duration::from_secs(10))?;
    db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS binding(id INTEGER PRIMARY KEY CHECK(id=1),url TEXT,company INTEGER,est TEXT,token TEXT,dirs TEXT,env TEXT);
      CREATE TABLE IF NOT EXISTS queue(sha TEXT PRIMARY KEY,name TEXT NOT NULL,raw BLOB,receipt TEXT,error TEXT,tries INTEGER DEFAULT 0,next INTEGER DEFAULT 0,delivered INTEGER);
      CREATE TABLE IF NOT EXISTS health(id INTEGER PRIMARY KEY CHECK(id=1),message TEXT NOT NULL);")?;
    db.execute_batch(crate::monitor::SCHEMA)?;
    Ok(db)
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
    pub company: i64,
    pub est: String,
    pub token: String,
    pub dirs: Vec<PathBuf>,
    pub env: String,
}
#[derive(Deserialize)]
struct Binding {
    company_id: i64,
    establishment: String,
}
pub fn verify(db: &Connection, c: &mut Config) -> Result<String> {
    let url = Url::parse(&c.url)?;
    ensure!(
        url.scheme() == "https"
            && url.host_str().is_some()
            && url.username().is_empty()
            && url.password().is_none()
            && url.query().is_none()
            && url.fragment().is_none(),
        "Informe a URL HTTPS do Escritura"
    );
    ensure!(
        c.company > 0 && matches!(c.env.as_str(), "beta-producao" | "piloto-producao-restrita"),
        "Configuração incompleta"
    );
    c.url = url.to_string().trim_end_matches('/').to_string();
    if let Some(old) = load(db)? {
        ensure!(
            (&c.url, c.company, &c.env) == (&old.url, old.company, &old.env)
                && (c.est.is_empty() || c.est == old.est),
            "Esta instalação já está vinculada a outro destino"
        );
        if c.token.is_empty() {
            c.token = old.token;
        }
    }
    ensure!(!c.token.is_empty(), "Informe a credencial desta integração");
    let binding: Binding = client()?
        .get(format!(
            "{}/integrations/v1/companies/{}/batches/binding",
            c.url, c.company
        ))
        .bearer_auth(&c.token)
        .send()
        .context("Não foi possível conectar ao servidor do Escritura")?
        .error_for_status()
        .map_err(|e| {
            anyhow::anyhow!(
                "O servidor recusou a credencial ou a empresa (HTTP {})",
                e.status().map(|s| s.as_u16()).unwrap_or(0)
            )
        })?
        .json()
        .context("Resposta de pareamento inválida")?;
    ensure!(
        binding.company_id == c.company
            && !binding.establishment.is_empty()
            && (c.est.is_empty() || binding.establishment == c.est),
        "Credencial de outro estabelecimento"
    );
    Ok(binding.establishment)
}
pub fn configure(db: &mut Connection, mut c: Config) -> Result<()> {
    c.dirs = validate_dirs(&c.dirs)?;
    c.est = verify(db, &mut c)?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if let Some(old) = load(&tx)? {
        ensure!(
            (old.url, old.company, old.est, old.env)
                == (c.url.clone(), c.company, c.est.clone(), c.env.clone()),
            "Esta instalação já está vinculada a outro destino"
        );
    }
    tx.execute("INSERT INTO binding VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET token=excluded.token,dirs=excluded.dirs",params![c.url,c.company,c.est,c.token,serde_json::to_string(&c.dirs)?,c.env])?;
    tx.execute(
        "UPDATE runtime SET net='',net_until=0,contact=? WHERE net!='limite'",
        [now()],
    )?;
    tx.commit()?;
    Ok(())
}
pub fn validate_dirs(paths: &[PathBuf]) -> Result<Vec<PathBuf>> {
    ensure!(!paths.is_empty(), "Selecione pelo menos uma pasta");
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
    env: String,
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
        .post(format!(
            "{}/integrations/v1/companies/{}/batches",
            c.url, c.company
        ))
        .query(&[
            ("establishment", c.est.as_str()),
            ("env", &c.env),
            ("filename", name),
            ("origin", "Agente"),
        ])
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
            && receipt.establishment == c.est
            && receipt.env == c.env,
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
        .get(format!(
            "{}/integrations/v1/companies/{}/batches/{}",
            c.url, c.company, key
        ))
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
            && report["env"].as_str() == Some(&c.env),
        "Resposta de processamento incompatível"
    );
    db.execute(
        "UPDATE runtime SET contact=?, net='online', net_until=0",
        [now()],
    )?;
    let file = report["files"].get(0);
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
pub fn cycle(db: &Connection, http: &Client) -> Result<()> {
    if let Some(c) = load(db)? {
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
    fn available_xml_wakes_its_pending_event() {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(
            "CREATE TABLE queue(sha TEXT PRIMARY KEY,receipt TEXT,next INTEGER,delivered INTEGER);",
        )
        .unwrap();
        db.execute_batch(crate::monitor::SCHEMA).unwrap();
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
        let report=serde_json::json!({"protocol":protocol,"sha":"doc","establishment":cfg.est,"env":cfg.env,"files":[{"state":"disponivel"}]}).to_string();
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
