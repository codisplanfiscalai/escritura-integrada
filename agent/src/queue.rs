use anyhow::{bail, ensure, Context, Result};
use reqwest::{blocking::Client, redirect::Policy, StatusCode, Url};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::Read,
    path::{Path, PathBuf},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

const LIMIT: u64 = 8 * 1024 * 1024;
pub fn directory() -> Result<PathBuf> {
    let root = dirs::data_local_dir()
        .context("Pasta do usuário indisponível")?
        .join("EscrituraSync");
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
pub fn configure(db: &mut Connection, mut c: Config) -> Result<()> {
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
        c.company > 0
            && !c.token.is_empty()
            && matches!(c.env.as_str(), "beta-producao" | "piloto-producao-restrita")
            && !c.dirs.is_empty(),
        "Configuração incompleta"
    );
    c.url = url.to_string().trim_end_matches('/').to_string();
    for p in &mut c.dirs {
        *p = p.canonicalize()?;
        ensure!(p.is_dir(), "Pasta inválida");
    }
    let binding: Binding = client()?
        .get(format!(
            "{}/integrations/v1/companies/{}/batches/binding",
            c.url, c.company
        ))
        .bearer_auth(&c.token)
        .send()?
        .error_for_status()?
        .json()?;
    ensure!(
        binding.company_id == c.company && binding.establishment == c.est,
        "Credencial de outro estabelecimento"
    );
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if let Some(old) = load(&tx)? {
        ensure!(
            (old.url, old.company, old.est, old.env)
                == (c.url.clone(), c.company, c.est.clone(), c.env.clone()),
            "Esta instalação já está vinculada a outro destino"
        );
    }
    tx.execute("INSERT INTO binding VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET token=excluded.token,dirs=excluded.dirs",params![c.url,c.company,c.est,c.token,serde_json::to_string(&c.dirs)?,c.env])?;
    tx.commit()?;
    Ok(())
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
pub fn scan(db: &Connection, dir: &Path) -> Result<()> {
    let mut problem = None;
    for entry in fs::read_dir(dir)? {
        let result = (|| -> Result<()> {
            let entry = entry?;
            let path = entry.path();
            if !entry.file_type()?.is_file()
                || !path
                    .extension()
                    .is_some_and(|s| s.eq_ignore_ascii_case("xml"))
            {
                return Ok(());
            }
            let file = fs::File::open(&path)?;
            let before = file.metadata()?;
            ensure!(
                before.len() <= LIMIT,
                "Arquivo excede 8 MiB: {}",
                path.display()
            );
            if before.modified()?.elapsed().unwrap_or_default() < Duration::from_secs(2) {
                return Ok(());
            }
            let mut raw = Vec::new();
            file.take(LIMIT + 1).read_to_end(&mut raw)?;
            if raw.len() as u64 != before.len()
                || path.metadata()?.modified()? != before.modified()?
            {
                return Ok(());
            }
            let sha = format!("{:x}", Sha256::digest(&raw));
            db.execute(
                "INSERT OR IGNORE INTO queue(sha,name,raw) VALUES(?,?,?)",
                params![sha, entry.file_name().to_string_lossy(), raw],
            )?;
            Ok(())
        })();
        if let Err(e) = result {
            problem = Some(e);
        }
    }
    if let Some(e) = problem {
        return Err(e);
    }
    Ok(())
}
#[derive(Deserialize)]
struct Receipt {
    protocol: String,
    sha256: String,
    company_id: i64,
    establishment: String,
    env: String,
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
        bail!("Servidor retornou HTTP {}", r.status().as_u16())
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
    let row=db.query_row("SELECT sha,name,raw,tries FROM queue WHERE receipt IS NULL AND next<=? ORDER BY next,rowid LIMIT 1",[now()],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get(2)?,r.get::<_,u32>(3)?))).optional()?;
    let Some((sha, name, raw, tries)) = row else {
        return Ok(false);
    };
    match send(http, c, &name, &sha, raw) {
        Ok(key) => {
            db.execute("UPDATE queue SET raw=NULL,receipt=?,error=NULL,delivered=? WHERE sha=? AND receipt IS NULL",params![key,now(),sha])?;
        }
        Err(e) => {
            db.execute(
                "UPDATE queue SET tries=tries+1,error=?,next=? WHERE sha=? AND receipt IS NULL",
                params![e.to_string(), now() + (5_i64 << tries.min(8)), sha],
            )?;
        }
    }
    Ok(true)
}
pub fn cycle(db: &Connection, http: &Client) -> Result<()> {
    if let Some(c) = load(db)? {
        let mut errors = Vec::new();
        for dir in &c.dirs {
            if let Err(e) = scan(db, dir) {
                errors.push(format!("{}: {e}", dir.display()))
            }
        }
        db.execute(
            "INSERT OR REPLACE INTO health VALUES(1,?)",
            [errors.join("\n")],
        )?;
        for _ in 0..50 {
            if !dispatch(db, http, &c)? {
                break;
            }
        }
    }
    Ok(())
}
pub fn status(db: &Connection) -> Result<serde_json::Value> {
    let mut st=db.prepare("SELECT name,receipt,error,delivered FROM queue ORDER BY COALESCE(delivered,9223372036854775807) DESC,rowid DESC LIMIT 100")?;
    let files=st.query_map([],|r|Ok(serde_json::json!({"name":r.get::<_,String>(0)?,"receipt":r.get::<_,Option<String>>(1)?,"error":r.get::<_,Option<String>>(2)?,"delivered":r.get::<_,Option<i64>>(3)?})))?.collect::<rusqlite::Result<Vec<_>>>()?;
    let config = load(db)?.map(|mut c| {
        c.token.clear();
        c
    });
    let health = db
        .query_row("SELECT message FROM health", [], |r| r.get::<_, String>(0))
        .optional()?;
    Ok(serde_json::json!({"config":config,"files":files,"error":health}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        io::{Read, Write},
        net::TcpListener,
        thread,
    };
    #[test]
    fn reconnect_after_restart_requires_matching_receipt() {
        let path = std::env::temp_dir().join(format!("escritura-test-{}.db", std::process::id()));
        let _ = fs::remove_file(&path);
        let raw = b"<synthetic/>";
        let sha = format!("{:x}", Sha256::digest(raw));
        let db = Connection::open(&path).unwrap();
        db.execute_batch("CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT,error TEXT,tries INTEGER DEFAULT 0,next INTEGER DEFAULT 0,delivered INTEGER)").unwrap();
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
