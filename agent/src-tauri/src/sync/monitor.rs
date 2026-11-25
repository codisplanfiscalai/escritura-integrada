//! Observações locais. A classificação definitiva pertence ao recibo do Escritura.
use crate::queue::{now, LIMIT};
use anyhow::{ensure, Context, Result};
use quick_xml::{events::Event, Reader};
use rusqlite::{params, Connection, OptionalExtension};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::Read,
    path::Path,
    time::{Duration, UNIX_EPOCH},
};
use walkdir::WalkDir;

pub const SCHEMA:&str="
CREATE TABLE IF NOT EXISTS runtime(id INTEGER PRIMARY KEY,paused INTEGER NOT NULL DEFAULT 0,recursive INTEGER NOT NULL DEFAULT 0,heartbeat INTEGER DEFAULT 0,worker INTEGER DEFAULT 0,scanned INTEGER DEFAULT 0,contact INTEGER DEFAULT 0,net TEXT DEFAULT '',net_until INTEGER DEFAULT 0);
INSERT OR IGNORE INTO runtime(id) VALUES(1);
CREATE TABLE IF NOT EXISTS observed(path TEXT PRIMARY KEY,size INTEGER NOT NULL,mtime TEXT NOT NULL,verified INTEGER NOT NULL,sha TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS metadata(sha TEXT PRIMARY KEY,kind TEXT NOT NULL,doc TEXT NOT NULL,path TEXT NOT NULL,size INTEGER NOT NULL,noticed INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS metadata_document ON metadata(doc) WHERE doc<>'';
CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY,checked INTEGER,count INTEGER,added INTEGER,detail TEXT);
CREATE TABLE IF NOT EXISTS file_holds(sha TEXT PRIMARY KEY,reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS processing(sha TEXT PRIMARY KEY,state TEXT NOT NULL,detail TEXT NOT NULL,due INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS processing_due ON processing(due) WHERE due>0;
CREATE INDEX IF NOT EXISTS queue_pending ON queue(next) WHERE receipt IS NULL;
CREATE INDEX IF NOT EXISTS queue_delivered ON queue(delivered) WHERE receipt IS NOT NULL;
CREATE TABLE IF NOT EXISTS frontend(id INTEGER PRIMARY KEY,pid INTEGER);
CREATE TABLE IF NOT EXISTS panel(id INTEGER PRIMARY KEY,pid INTEGER,visible INTEGER,activations INTEGER DEFAULT 0);
";

fn identify(raw: &[u8]) -> (String, String) {
    let mut reader = Reader::from_reader(raw);
    let mut kind = String::new();
    let mut target = false;
    let mut key = String::new();
    let mut depth: usize = 0;
    let mut has_root = false;
    let review = || ("XML para revisão".to_owned(), String::new());
    loop {
        let event = match reader.read_event() {
            Ok(e) => e,
            Err(_) => return review(),
        };
        let opens = matches!(event, Event::Start(_));
        match event {
            Event::Start(e) | Event::Empty(e) => {
                let name = e.local_name();
                let tag: &[u8] = name.as_ref();
                if depth == 0 {
                    if has_root {
                        return review();
                    }
                    has_root = true;
                    kind = match tag {
                        b"nfeProc" | b"NFe" => "NF-e / NFC-e",
                        b"cteProc" | b"CTe" => "CT-e",
                        b"cteOSProc" | b"CTeOS" => "CT-e OS",
                        b"nf3eProc" | b"NF3e" => "NF3e",
                        b"nfcomProc" | b"NFCom" => "NFCom",
                        b"NFSe" | b"CompNfse" | b"Nfse" => "NFS-e",
                        b"mdfeProc" | b"MDFe" => "MDF-e",
                        b"evento" | b"envEvento" | b"eventoCTe" | b"procEventoNFe"
                        | b"procEventoCTe" | b"procEventoMDFe" => "Evento fiscal",
                        _ => "XML para revisão",
                    }
                    .into();
                }
                if opens {
                    depth += 1;
                }
                target = opens
                    && matches!(
                        tag,
                        b"chNFe"
                            | b"chCTe"
                            | b"chNFCom"
                            | b"chNF3e"
                            | b"chMDFe"
                            | b"mod"
                            | b"tpEvento"
                    );
                if matches!(
                    tag,
                    b"infNFe"
                        | b"infCte"
                        | b"infCTe"
                        | b"infNFCom"
                        | b"infNF3e"
                        | b"infMDFe"
                        | b"infNFSe"
                ) {
                    for a in e.attributes() {
                        let Ok(a) = a else { return review() };
                        if a.key.as_ref() == b"Id" {
                            let id = String::from_utf8_lossy(&a.value);
                            if tag == b"infNFSe" {
                                key = id.chars().take(64).collect();
                            } else if let Some(s) = id.get(id.len().saturating_sub(44)..) {
                                if s.len() == 44 && s.bytes().all(|v| v.is_ascii_alphanumeric()) {
                                    key = s.to_owned();
                                }
                            }
                        }
                    }
                }
            }
            Event::Text(e) if target => {
                let s: &[u8] = e.as_ref();
                if s.len() == 44 && s.iter().all(u8::is_ascii_alphanumeric) {
                    key = String::from_utf8_lossy(s).into_owned();
                } else if kind == "NF-e / NFC-e" {
                    if s == b"65" {
                        kind = "NFC-e".into()
                    } else if s == b"55" {
                        kind = "NF-e".into()
                    }
                } else if kind == "Evento fiscal" && matches!(s, b"110111" | b"110112") {
                    kind = "Cancelamento".into();
                }
                target = false;
            }
            Event::End(_) => {
                let Some(n) = depth.checked_sub(1) else {
                    return review();
                };
                depth = n;
                target = false;
            }
            Event::DocType(_) => return review(),
            Event::Eof => break,
            _ => {}
        }
    }
    if !has_root || depth != 0 {
        return review();
    }
    (kind, key)
}

pub(crate) fn classify(raw: &[u8]) -> (String, String) {
    let start = raw
        .strip_prefix(&[0xef, 0xbb, 0xbf])
        .unwrap_or(raw)
        .trim_ascii_start();
    if start.starts_with(b"<") {
        identify(start)
    } else if raw.starts_with(b"PK\x03\x04") || raw.starts_with(b"PK\x05\x06") {
        ("ZIP".into(), String::new())
    } else if start.starts_with(b"|0000|") {
        ("SPED".into(), String::new())
    } else if !raw.contains(&0) {
        ("TXT / leiaute a verificar".into(), String::new())
    } else {
        ("Arquivo para revisão".into(), String::new())
    }
}
pub fn enqueue(db: &Connection, name: &str, source: &str, raw: &[u8]) -> Result<(String, bool)> {
    ensure!(
        !raw.is_empty() && raw.len() as u64 <= LIMIT,
        "Arquivo vazio ou maior que 8 MiB"
    );
    ensure!(
        !name.is_empty()
            && name.len() <= 240
            && !name
                .chars()
                .any(|c| c.is_control() || matches!(c, '/' | '\\')),
        "Nome de arquivo inválido"
    );
    let sha = format!("{:x}", Sha256::digest(raw));
    let start = raw
        .strip_prefix(&[0xef, 0xbb, 0xbf])
        .unwrap_or(raw)
        .trim_ascii_start();
    let (kind, key) = classify(raw);
    let added = db.execute(
        "INSERT OR IGNORE INTO queue(sha,name,raw) VALUES(?,?,?)",
        params![sha, name, raw],
    )? != 0;
    db.execute(
        "INSERT OR IGNORE INTO metadata VALUES(?,?,?,?,?,?)",
        params![sha, kind, key, source, raw.len(), now()],
    )?;
    db.execute(
        "INSERT OR IGNORE INTO captures VALUES(?,?,?)",
        params![sha, source, now()],
    )?;
    if added && start.starts_with(b"<") {
        if let Some(period) = crate::documents::fiscal_period(raw) {
            db.execute(
                "INSERT OR IGNORE INTO file_competence VALUES(?,?)",
                params![sha, period],
            )?;
        }
    }
    if start.starts_with(b"<") && crate::access::analytics(db)? {
        crate::documents::archive(db, &sha, raw)?;
    }
    Ok((sha, added))
}

fn observe(db: &Connection, path: &Path) -> Result<bool> {
    let source = path
        .to_str()
        .context("Nome de arquivo incompatível com UTF-8")?;
    let initial = path.symlink_metadata()?;
    if !initial.is_file() {
        return Ok(false);
    }
    ensure!(initial.len() <= LIMIT, "{} excede 8 MiB", path.display());
    let modified = initial.modified()?;
    if modified.elapsed().unwrap_or_default() < Duration::from_secs(2) {
        return Ok(false);
    }
    let stamp = modified.duration_since(UNIX_EPOCH)?.as_nanos().to_string();
    let cached = db
        .query_row(
            "SELECT 1 FROM observed WHERE path=? AND size=? AND mtime=? AND verified>?",
            params![source, initial.len(), stamp, now() - 86400],
            |_| Ok(()),
        )
        .optional()?
        .is_some();
    if cached {
        return Ok(false);
    }
    let mut raw = Vec::with_capacity(initial.len() as usize);
    fs::File::open(path)?
        .take(LIMIT + 1)
        .read_to_end(&mut raw)?;
    let after = path.symlink_metadata()?;
    if !after.is_file() || raw.len() as u64 != initial.len() || after.modified()? != modified {
        return Ok(false);
    }
    let tx = db.unchecked_transaction()?;
    let (sha, added) = enqueue(
        &tx,
        &path.file_name().unwrap_or_default().to_string_lossy(),
        source,
        &raw,
    )?;
    tx.execute("INSERT INTO observed VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime=excluded.mtime,verified=excluded.verified,sha=excluded.sha",params![source,initial.len(),stamp,now(),sha])?;
    tx.commit()?;
    Ok(added)
}

pub fn scan(db: &Connection, dir: &Path, recursive: bool) -> Result<()> {
    let folder = dir.to_string_lossy();
    let filter: String = db.query_row("SELECT extensions FROM sync_options", [], |r| r.get(0))?;
    let mut seen = 0;
    let mut added = 0;
    let mut errors: Vec<String> = Vec::new();
    let mut walker = WalkDir::new(dir)
        .follow_links(false)
        .follow_root_links(false)
        .min_depth(1);
    if !recursive {
        walker = walker.max_depth(1)
    }
    for item in walker {
        let result = (|| -> Result<()> {
            let entry = item?;
            let path = entry.path();
            if entry.file_type().is_file()
                && (filter == "*"
                    || path
                        .extension()
                        .and_then(|s| s.to_str())
                        .is_some_and(|ext| {
                            filter
                                .split(',')
                                .any(|allowed| allowed.eq_ignore_ascii_case(ext))
                        }))
            {
                seen += 1;
                if observe(db, path).with_context(|| path.display().to_string())? {
                    added += 1
                }
            }
            Ok(())
        })();
        if let Err(e) = result {
            if errors.len() < 4 {
                errors.push(format!("{e:#}"));
            }
        }
    }
    let detail = errors.join(" · ");
    db.execute("INSERT INTO folders VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET checked=excluded.checked,count=excluded.count,added=excluded.added,detail=excluded.detail",params![folder,now(),seen,added,detail])?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn models_and_events_are_local_observations() {
        let key = "1".repeat(44);
        let raw = format!("<NFe><infNFe Id='NFe{key}'><ide><mod>55</mod></ide></infNFe></NFe>");
        assert_eq!(identify(raw.as_bytes()), ("NF-e".into(), key));
        assert_eq!(identify(b"<NFe><ide>").0, "XML para revisão");
        assert_eq!(
            identify(b"<nfeProc><NFe><ide><mod>65</mod></ide></NFe></nfeProc>").0,
            "NFC-e"
        );
        assert_eq!(
            identify(
                b"<procEventoNFe><evento><tpEvento>110111</tpEvento></evento></procEventoNFe>"
            )
            .0,
            "Cancelamento"
        );
        assert_eq!(identify(b"<!DOCTYPE x><x/>").0, "XML para revisão");
    }
    #[test]
    fn unchanged_bytes_and_duplicate_sources_keep_one_queue_entry() {
        let dir = std::env::temp_dir().join(format!("escritura-scan-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("sub")).unwrap();
        let time = std::fs::FileTimes::new()
            .set_modified(std::time::SystemTime::now() - Duration::from_secs(10));
        for name in ["um.xml", "sub/dois.xml"] {
            let p = dir.join(name);
            fs::write(&p, b"<NFe/>").unwrap();
            fs::File::options()
                .write(true)
                .open(p)
                .unwrap()
                .set_times(time)
                .unwrap();
        }
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT,next INTEGER,delivered INTEGER);").unwrap();
        db.execute_batch(SCHEMA).unwrap();
        db.execute_batch(crate::access::SCHEMA).unwrap();
        scan(&db, &dir, false).unwrap();
        scan(&db, &dir, true).unwrap();
        scan(&db, &dir, true).unwrap();
        assert_eq!(db.query_row("SELECT (SELECT count(*) FROM queue),(SELECT count(*) FROM observed),added FROM folders",[],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,i64>(1)?,r.get::<_,i64>(2)?))).unwrap(),(1,2,0));
        assert_eq!(fs::read(dir.join("um.xml")).unwrap(), b"<NFe/>");
        fs::remove_dir_all(dir).unwrap();
    }
}
