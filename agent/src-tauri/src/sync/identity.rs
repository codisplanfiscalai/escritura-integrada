//! Adaptadores da fila para autenticação, permissões e migrações do template.
use crate::{app_state::SharedState, commands::auth, db, security};
use anyhow::{anyhow, ensure, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use rusqlite::{params, Connection, OptionalExtension};
use std::{
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
};

fn slot() -> &'static Mutex<Option<(PathBuf, String)>> {
    static SLOT: OnceLock<Mutex<Option<(PathBuf, String)>>> = OnceLock::new();
    SLOT.get_or_init(Default::default)
}
pub fn attached(path: &Path, token: &str) {
    *slot().lock().unwrap_or_else(|e| e.into_inner()) = Some((path.to_owned(), token.to_owned()));
}
pub fn lock() {
    if let Some((p, t)) = slot().lock().unwrap_or_else(|e| e.into_inner()).take() {
        if let Ok(db) = db::open_connection(&p) {
            let _ = db.execute("DELETE FROM user_sessions WHERE session_token=?", [t]);
        }
    }
}
#[cfg(any(feature = "desktop", feature = "mobile"))]
pub(crate) fn company_reader(conn: &Connection) -> Result<Option<i64>> {
    let session = slot()
        .lock()
        .map_err(|_| anyhow!("Sessão indisponível."))?
        .clone();
    let (_, token) = session.ok_or_else(|| anyhow!("Entre com seu usuário e senha."))?;
    let user = auth::require_session_by_token(conn, &token).map_err(anyhow::Error::msg)?;
    ensure!(
        auth::has_permission(conn, &user, "empresas:view").map_err(anyhow::Error::msg)?,
        "Seu perfil não permite consultar empresas."
    );
    Ok((!user.master_user).then_some(user.user_id))
}
pub fn guard(permission: &str) -> Result<()> {
    let saved = slot()
        .lock()
        .map_err(|_| anyhow!("Sessão indisponível"))?
        .clone();
    let (path, token) = saved.ok_or_else(|| anyhow!("Entre com seu usuário e senha."))?;
    let conn = db::open_connection(&path).map_err(anyhow::Error::msg)?;
    let id = auth::require_session_by_token(&conn, &token).map_err(anyhow::Error::msg)?;
    ensure!(
        auth::has_permission(&conn, &id, permission).map_err(anyhow::Error::msg)?,
        "Seu perfil não permite essa operação."
    );
    if !id.master_user && (permission == "sync:view" || permission == "config:manage") {
        let stored: String = conn.query_row(
            "SELECT valor FROM app_settings WHERE chave='escritura.diretorio_fila'",
            [],
            |r| r.get(0),
        )?;
        if let Some(est) = bound_establishment(Path::new(&stored))? {
            let allowed:bool=conn.query_row("SELECT EXISTS(SELECT 1 FROM usuarios_empresas u JOIN empresas e ON e.id=u.empresa_id WHERE u.usuario_id=? AND e.ativo=1 AND replace(replace(replace(e.documento,'.',''),'/',''),'-','')=?)",params![id.user_id,est],|r|r.get(0))?;
            ensure!(
                allowed,
                "Seu usuário não tem acesso ao estabelecimento da instalação."
            );
        }
    }
    Ok(())
}
fn bound_establishment(data: &Path) -> Result<Option<String>> {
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
pub fn connect_company(est: &str, name: &str) -> Result<i64> {
    let state = SharedState::new();
    state.init().map_err(anyhow::Error::msg)?;
    let conn = db::open_connection(&state.db_path().map_err(anyhow::Error::msg)?)
        .map_err(anyhow::Error::msg)?;
    let tx = conn.unchecked_transaction()?;
    let id=match tx.query_row("SELECT id FROM empresas WHERE replace(replace(replace(documento,'.',''),'/',''),'-','')=? ORDER BY ativo DESC,id LIMIT 1",[est],|r|r.get::<_,i64>(0)).optional()? {
        Some(id)=>id,
        None=>{tx.execute("INSERT INTO empresas(nome,documento,ativo,created_at,updated_at) VALUES(?,?,1,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",[name,est])?;tx.last_insert_rowid()}
    };
    tx.execute("INSERT OR IGNORE INTO usuarios_empresas(usuario_id,empresa_id,created_at) SELECT id,?,CURRENT_TIMESTAMP FROM usuarios WHERE master_user=1",[id])?;
    tx.commit()?;
    Ok(id)
}
pub fn import_legacy(path: &Path, data: &Path) -> Result<()> {
    let mut core = db::open_connection(path).map_err(anyhow::Error::msg)?;
    let installation = if data.join("fila.db").is_file() {
        data.to_path_buf()
    } else {
        crate::queue::directory()?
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
pub fn cli(input: &serde_json::Value, first: bool) -> Result<()> {
    let state = SharedState::new();
    state.init().map_err(anyhow::Error::msg)?;
    let path = state.db_path().map_err(anyhow::Error::msg)?;
    let mut conn = db::open_connection(&path).map_err(anyhow::Error::msg)?;
    let login = input["login"].as_str().unwrap_or("").trim();
    let pass = input["password"].as_str().unwrap_or("");
    if first {
        let tx = conn.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
        ensure!(
            (2..=64).contains(&login.len()),
            "Informe um usuário de 2 a 64 caracteres."
        );
        security::load_password_policy(&tx)
            .map_err(anyhow::Error::msg)?
            .validate(pass)
            .map_err(anyhow::Error::msg)?;
        ensure!(tx.execute("UPDATE usuarios SET login=?1,nome=?1,senha_hash=?2,senha_provisoria=0 WHERE master_user=1 AND senha_provisoria=1",params![login,security::hash_password(pass).map_err(anyhow::Error::msg)?])?==1,"O primeiro acesso já foi concluído.");
        tx.commit()?;
    } else {
        let row:Option<(i64,String,bool)>=conn.query_row("SELECT id,senha_hash,master_user FROM usuarios WHERE lower(login)=lower(?) AND ativo=1 AND senha_provisoria=0",[login],|r| Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
        let hash = row.as_ref().map(|row| row.1.as_str());
        ensure!(
            auth::password_matches(&conn, login, pass, hash).map_err(anyhow::Error::msg)?,
            "Credenciais inválidas."
        );
        let (uid, _, master) = row.ok_or_else(|| anyhow!("Credenciais inválidas."))?;
        if !master {
            let allowed:bool=conn.query_row("SELECT EXISTS(SELECT 1 FROM usuarios_perfis u JOIN perfis_acesso p ON p.id=u.perfil_id AND p.ativo=1 JOIN perfis_permissoes r ON r.perfil_id=p.id WHERE u.usuario_id=? AND r.permissao_chave='config:manage')",[uid],|r|r.get(0))?;
            ensure!(allowed, "Operação restrita ao administrador.");
            if let Some(est) = bound_establishment(&crate::queue::directory()?)? {
                let linked:bool=conn.query_row("SELECT EXISTS(SELECT 1 FROM usuarios_empresas u JOIN empresas e ON e.id=u.empresa_id WHERE u.usuario_id=? AND e.ativo=1 AND replace(replace(replace(e.documento,'.',''),'/',''),'-','')=?)",params![uid,est],|r|r.get(0))?;
                ensure!(
                    linked,
                    "O estabelecimento não está autorizado para o usuário."
                );
            }
        }
    }
    Ok(())
}
