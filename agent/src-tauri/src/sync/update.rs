//! O supervisor instalado permanece disponível enquanto uma versão é provada.
use crate::queue::directory;
use anyhow::{ensure, Context, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use ed25519_dalek::{Signature, VerifyingKey};
use rusqlite::OptionalExtension;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    fs, io,
    path::{Path, PathBuf},
    process::{Child, Command},
    thread,
    time::{Duration, Instant},
};

#[derive(Deserialize)]
struct Envelope {
    manifest: String,
    signature: String,
}
#[derive(Deserialize)]
struct Manifest {
    version: semver::Version,
    platform: String,
    sha256: String,
}
fn name() -> &'static str {
    if cfg!(windows) {
        "worker.exe"
    } else {
        "worker"
    }
}
fn verify(raw: &[u8], key: &str) -> Result<Manifest> {
    let envelope: Envelope = serde_json::from_slice(raw)?;
    let key: [u8; 32] = STANDARD
        .decode(key)?
        .try_into()
        .map_err(|_| anyhow::anyhow!("Chave de assinatura inválida"))?;
    VerifyingKey::from_bytes(&key)?.verify_strict(
        envelope.manifest.as_bytes(),
        &Signature::from_slice(&STANDARD.decode(envelope.signature)?)?,
    )?;
    Ok(serde_json::from_str(&envelope.manifest)?)
}
fn embedded_key() -> Option<&'static str> {
    option_env!("ESCRITURA_AGENT_UPDATE_PUBLIC_KEY")
        .map(str::trim)
        .filter(|key| !key.is_empty())
}

fn trusted_key(db: &rusqlite::Connection) -> Result<String> {
    if let Some(key) = embedded_key() {
        return Ok(key.to_owned());
    }
    db.query_row(
        "SELECT public_key FROM update_trust WHERE id=1",
        [],
        |row| row.get(0),
    )
    .optional()?
    .context("Cadastre a chave pública de atualização do escritório.")
}

pub fn trust_key(path: &Path, expected_fingerprint: &str) -> Result<String> {
    let public = fs::read_to_string(path)?;
    let key = public.trim();
    let bytes: [u8; 32] = STANDARD
        .decode(key)?
        .try_into()
        .map_err(|_| anyhow::anyhow!("Chave Ed25519 inválida"))?;
    let verifying_key = VerifyingKey::from_bytes(&bytes)?;
    ensure!(!verifying_key.is_weak(), "Chave Ed25519 fraca");
    let fingerprint = format!("{:x}", Sha256::digest(bytes));
    ensure!(
        fingerprint.eq_ignore_ascii_case(expected_fingerprint.trim()),
        "Impressão digital SHA-256 divergente"
    );
    if let Some(built_in) = embedded_key() {
        ensure!(
            key == built_in,
            "A instalação já fixa outra chave de distribuição"
        );
    } else {
        let mut db = versions()?;
        let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
        tx.execute(
            "INSERT OR IGNORE INTO update_trust(id,public_key) VALUES(1,?)",
            [key],
        )?;
        ensure!(
            trusted_key(&tx)? == key,
            "A instalação já fixou outra chave de distribuição"
        );
        tx.commit()?;
    }
    Ok(fingerprint)
}
fn current(db: &rusqlite::Connection) -> Result<String> {
    Ok(
        db.query_row("SELECT version FROM agent_version WHERE id=1", [], |r| {
            r.get(0)
        })?,
    )
}
fn versions() -> Result<rusqlite::Connection> {
    let db = crate::queue::open()?;
    db.execute_batch("CREATE TABLE IF NOT EXISTS agent_version(id INTEGER PRIMARY KEY,version TEXT NOT NULL,previous TEXT NOT NULL,generation INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS update_trust(id INTEGER PRIMARY KEY CHECK(id=1),public_key TEXT NOT NULL);")?;
    db.execute(
        "INSERT OR IGNORE INTO agent_version VALUES(1,?,'',0)",
        [env!("CARGO_PKG_VERSION")],
    )?;
    // Uma atualização pelo instalador pode substituir a versão-base usada pela 0.1.0.
    let local = semver::Version::parse(env!("CARGO_PKG_VERSION"))?;
    let saved = current(&db)?;
    if semver::Version::parse(&saved)? < local {
        db.execute("UPDATE agent_version SET version=?,previous='',generation=generation+1 WHERE id=1 AND version=?",rusqlite::params![local.to_string(),saved])?;
    }
    Ok(db)
}
fn worker(v: &str) -> Result<PathBuf> {
    let version = semver::Version::parse(v)?;
    if v == env!("CARGO_PKG_VERSION") {
        return Ok(std::env::current_exe()?);
    }
    Ok(directory()?
        .join("versions")
        .join(version.to_string())
        .join(name()))
}
#[cfg(feature = "desktop")]
pub fn updated_binary() -> Result<Option<PathBuf>> {
    let v = current(&versions()?)?;
    Ok(if v != env!("CARGO_PKG_VERSION") {
        Some(worker(&v)?)
    } else {
        None
    })
}
pub fn stage(package: &Path, envelope: &Path) -> Result<()> {
    let _guard =
        crate::instance::acquire("update")?.context("Outra atualização está em andamento")?;
    let mut db = versions()?;
    let key = trusted_key(&db)?;
    let m = verify(&fs::read(envelope)?, &key)?;
    ensure!(
        m.platform == format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH),
        "Plataforma incompatível"
    );
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    let old = current(&tx)?;
    ensure!(
        m.version > semver::Version::parse(&old)?,
        "Versão deve ser superior"
    );
    let file = worker(&m.version.to_string())?;
    fs::create_dir_all(file.parent().unwrap())?;
    let tmp = file.with_extension("stage");
    fs::copy(package, &tmp)?;
    let mut hash = Sha256::new();
    io::copy(&mut fs::File::open(&tmp)?, &mut hash)?;
    ensure!(
        format!("{:x}", hash.finalize()) == m.sha256,
        "Hash do pacote divergente"
    );
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&tmp, fs::Permissions::from_mode(0o700))?;
    }
    fs::File::open(&tmp)?.sync_all()?;
    fs::rename(&tmp, &file)?;
    // O teste de saúde abre a mesma fila. Evita manter a trava durante o subprocesso.
    tx.commit()?;
    let mut child = Command::new(&file).arg("--health").spawn()?;
    let start = Instant::now();
    loop {
        if let Some(status) = child.try_wait()? {
            ensure!(status.success(), "Teste de saúde da atualização falhou");
            break;
        }
        if start.elapsed() > Duration::from_secs(20) {
            let _ = child.kill();
            let _ = child.wait();
            anyhow::bail!("Tempo de verificação excedido")
        }
        thread::sleep(Duration::from_millis(100))
    }
    ensure!(db.execute("UPDATE agent_version SET previous=version,version=?,generation=generation+1 WHERE id=1 AND version=?",rusqlite::params![m.version.to_string(),old])?==1,"Atualização concorrente");
    Ok(())
}
struct Running(Child);
impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
pub fn supervise(session: bool) -> Result<()> {
    let db = versions()?;
    let owner = crate::instance::new_owner()?;
    loop {
        if session && crate::instance::take("native.request") {
            return Ok(());
        }
        let v = current(&db)?;
        let result = Command::new(worker(&v)?)
            .arg("--worker")
            .arg(&owner)
            .spawn();
        if let Ok(child) = result {
            let mut child = Running(child);
            while child.0.try_wait()?.is_none() && current(&db)? == v {
                if session && crate::instance::take("native.request") {
                    return Ok(());
                }
                thread::sleep(Duration::from_millis(500))
            }
            if child.0.try_wait()?.and_then(|s| s.code()) == Some(75) {
                thread::sleep(Duration::from_secs(1));
                continue;
            }
            if current(&db)? != v {
                continue;
            }
        }
        db.execute("UPDATE agent_version SET version=previous,previous='' WHERE id=1 AND version=? AND previous<>''",[v])?;
        thread::sleep(Duration::from_secs(3));
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use ed25519_dalek::{Signer, SigningKey};
    #[test]
    fn rejects_changed_manifest_and_untrusted_signer() {
        let key = SigningKey::from_bytes(&[21; 32]);
        let public = STANDARD.encode(key.verifying_key().as_bytes());
        let msg = r#"{"version":"1.0.0","platform":"linux-x86_64","sha256":"test"}"#;
        let envelope = |s: &str| {
            serde_json::to_vec(&serde_json::json!({"manifest":s,"signature":STANDARD.encode(key.sign(msg.as_bytes()).to_bytes())})).unwrap()
        };
        assert!(verify(&envelope(msg), &public).is_ok());
        assert!(verify(&envelope(&msg.replace("1.0.0", "2.0.0")), &public).is_err());
        assert!(verify(&envelope(msg), &STANDARD.encode([7; 32])).is_err());
    }
}
