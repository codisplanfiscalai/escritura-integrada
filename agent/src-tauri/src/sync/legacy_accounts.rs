//! Migração idempotente das contas de instalações 0.3 para os perfis do template.
use crate::db;
use anyhow::{ensure, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use rusqlite::{params, Connection, OptionalExtension};
use std::path::Path;

pub(crate) fn bound_establishment(data: &Path) -> Result<Option<String>> {
    let queue = data.join("fila.db");
    if !queue.is_file() {
        return Ok(None);
    }
    let db = Connection::open_with_flags(queue, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let exists: bool = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name='binding')",
        [],
        |r| r.get(0),
    )?;
    if !exists {
        return Ok(None);
    }
    Ok(db
        .query_row("SELECT est FROM binding WHERE id=1", [], |r| r.get(0))
        .optional()?)
}
pub(crate) fn protect_binding(
    conn: &Connection,
    company_id: i64,
    next_document: Option<&str>,
) -> Result<()> {
    let state: Option<(String,String)> = conn.query_row(
        "SELECT COALESCE(e.documento,''),s.valor FROM empresas e JOIN app_settings s ON s.chave='escritura.diretorio_fila' WHERE e.id=?",
        [company_id], |r| Ok((r.get(0)?,r.get(1)?))).optional()?;
    if let Some((document, dir)) = state {
        let doc = document.replace(['.', '/', '-'], "");
        if next_document
            .map(|d| d.replace(['.', '/', '-'], ""))
            .as_deref()
            != Some(doc.as_str())
        {
            ensure!(bound_establishment(Path::new(&dir))?.as_deref() != Some(doc.as_str()),
                "O cadastro identifica a instalação que possui esta fila. Preserve a empresa e o CNPJ do vínculo.");
        }
    }
    Ok(())
}

/// Na primeira abertura desta versão, somente o vínculo já comprovado identifica o dono.
pub(crate) fn scope_integrations(path: &Path, data: &Path) -> Result<()> {
    let mut core = db::open_connection(path).map_err(anyhow::Error::msg)?;
    let tx = core.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if tx.execute("INSERT OR IGNORE INTO app_settings(chave,valor,created_at,updated_at) VALUES('escritura.integracoes_empresa_v1','1',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)", [])? == 0 {
        return Ok(());
    }
    let location: Option<String> = tx
        .query_row(
            "SELECT valor FROM app_settings WHERE chave='escritura.diretorio_fila'",
            [],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(est) = bound_establishment(location.as_deref().map(Path::new).unwrap_or(data))? {
        tx.execute("UPDATE integration_configs SET empresa_id=(SELECT min(id) FROM empresas WHERE documento=?1 HAVING count(*)=1) WHERE empresa_id IS NULL", [&est])?;
        tx.execute("UPDATE integration_logs SET empresa_id=(SELECT c.empresa_id FROM integration_configs c WHERE c.id=integration_logs.integration_id) WHERE empresa_id IS NULL",[])?;
    }
    tx.commit()?;
    Ok(())
}

pub(crate) fn import_legacy(path: &Path, data: &Path) -> Result<()> {
    let mut core = db::open_connection(path).map_err(anyhow::Error::msg)?;
    let installation = if data.join("fila.db").is_file() {
        data.to_path_buf()
    } else {
        crate::storage_contract::sync_data_dir()?
    };
    core.execute("INSERT OR IGNORE INTO app_settings(chave,valor,created_at,updated_at) VALUES('escritura.diretorio_fila',?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",[installation.to_string_lossy().as_ref()])?;
    let already: bool = core.query_row(
        "SELECT EXISTS(SELECT 1 FROM app_settings WHERE chave='escritura.usuarios_030')",
        [],
        |r| r.get(0),
    )?;
    if already {
        return Ok(());
    }
    let old_path = installation.join("fila.db");
    let mut users = Vec::new();
    if old_path.is_file() {
        let old =
            Connection::open_with_flags(old_path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let exists: bool = old.query_row(
            "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_users')",
            [],
            |r| r.get(0),
        )?;
        if exists {
            let mut q=old.prepare("SELECT login,salt,verifier,admin,active FROM local_users ORDER BY (admin AND active) DESC,rowid")?;
            for row in q.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, Vec<u8>>(1)?,
                    r.get::<_, Vec<u8>>(2)?,
                    r.get::<_, bool>(3)?,
                    r.get::<_, bool>(4)?,
                ))
            })? {
                users.push(row?)
            }
        }
    }
    let tx = core.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM app_settings WHERE chave='escritura.usuarios_030')",
        [],
        |r| r.get::<_, bool>(0),
    )? {
        return Ok(());
    }
    if !users.is_empty() {
        ensure!(
            users[0].3 && users[0].4,
            "Perfil legado sem administrador ativo."
        );
        for (i, (login, salt, hash, admin, active)) in users.into_iter().enumerate() {
            let encoded = format!(
                "sync030:{}:{}",
                STANDARD.encode(salt),
                STANDARD.encode(hash)
            );
            if i == 0 {
                ensure!(tx.execute("UPDATE usuarios SET login=?1,nome=?1,senha_hash=?2,senha_provisoria=0 WHERE master_user=1 AND senha_provisoria=1",params![login,encoded])?==1,"Já existe um administrador definitivo no perfil de destino.");
            } else {
                tx.execute("INSERT INTO usuarios(login,nome,senha_hash,administrador,ativo,created_at,updated_at) VALUES(?1,?1,?2,?3,?4,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",params![login,encoded,admin,active])?;
                let uid = tx.last_insert_rowid();
                let profile = if admin {
                    "Administração do sincronizador"
                } else {
                    "Consulta do sincronizador"
                };
                tx.execute("INSERT OR IGNORE INTO perfis_acesso(nome,descricao,created_at,updated_at) VALUES(?1,?1,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",[profile])?;
                let pid: i64 = tx.query_row(
                    "SELECT id FROM perfis_acesso WHERE nome=?",
                    [profile],
                    |r| r.get(0),
                )?;
                for perm in [
                    "dashboard:view",
                    "sync:view",
                    "relatorios:export",
                    "config:view",
                    "config:manage",
                ]
                .iter()
                .take(if admin { 5 } else { 3 })
                {
                    tx.execute("INSERT OR IGNORE INTO perfis_permissoes(perfil_id,permissao_chave,created_at) VALUES(?,?,CURRENT_TIMESTAMP)",params![pid,*perm])?;
                }
                tx.execute("INSERT OR IGNORE INTO usuarios_perfis(usuario_id,perfil_id,created_at) VALUES(?,?,CURRENT_TIMESTAMP)",[uid,pid])?;
                if let Some(ref est) = bound_establishment(&installation)? {
                    tx.execute("INSERT INTO empresas(nome,documento,created_at,updated_at) SELECT ?1,?1,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP WHERE NOT EXISTS(SELECT 1 FROM empresas WHERE documento=?1)",[est])?;
                    tx.execute("INSERT OR IGNORE INTO usuarios_empresas(usuario_id,empresa_id,created_at) SELECT ?,id,CURRENT_TIMESTAMP FROM empresas WHERE documento=?",params![uid,est])?;
                }
            }
        }
    }
    tx.execute("INSERT INTO app_settings(chave,valor,created_at,updated_at) VALUES('escritura.usuarios_030','1',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",[])?;
    tx.commit()?;
    Ok(())
}
