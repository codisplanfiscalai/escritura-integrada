//! Adaptadores da fila para autenticação, permissões e migrações do template.
use crate::{app_state::SharedState, commands::auth, db, security};
use anyhow::{anyhow, ensure, Result};
use crate::storage_contract::legacy_accounts::bound_establishment;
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
#[cfg(any(feature = "desktop", feature = "mobile"))]
pub(crate) fn check_company_access(
    conn: &Connection,
    id: i64,
    write: bool,
) -> Result<Option<i64>, String> {
    if write {
        guard("empresas:manage").map_err(|e| e.to_string())?;
    }
    let uid = company_reader(conn).map_err(|e| e.to_string())?;
    if let Some(user) = uid {
        if id > 0 && !conn.query_row("SELECT EXISTS(SELECT 1 FROM usuarios_empresas WHERE usuario_id=? AND empresa_id=?)",params![user,id],|r|r.get::<_,bool>(0)).map_err(|e|e.to_string())? {
            return Err("Empresa fora do escopo do usuário.".into());
        }
    }
    Ok(uid)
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
/// Resolve o ID do cadastro local. O ID remoto do Escritura pertence a outro banco.
pub fn settings_company(company_id: i64) -> Result<(String, String)> {
    let (path, token) = slot()
        .lock()
        .map_err(|_| anyhow!("Sessão indisponível"))?
        .clone()
        .ok_or_else(|| anyhow!("Entre com seu usuário e senha."))?;
    let conn = db::open_connection(&path).map_err(anyhow::Error::msg)?;
    let user = auth::require_session_by_token(&conn, &token).map_err(anyhow::Error::msg)?;
    for permission in ["empresas:view", "config:manage"] {
        ensure!(
            auth::has_permission(&conn, &user, permission).map_err(anyhow::Error::msg)?,
            "Seu perfil não permite configurar a empresa."
        );
    }
    ensure!(
        auth::company_allowed(&conn, &user, company_id).map_err(anyhow::Error::msg)?,
        "Empresa fora do escopo do usuário."
    );
    let (name, doc): (String, String) = conn
        .query_row(
            "SELECT nome, documento FROM empresas WHERE id=? AND ativo=1",
            [company_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()?
        .ok_or_else(|| anyhow!("Selecione uma empresa ativa."))?;
    let est = doc.replace(['.', '/', '-'], "");
    ensure!(
        est.len() == 14 && est.bytes().all(|b| b.is_ascii_digit()),
        "Informe o CNPJ do estabelecimento no cadastro da empresa."
    );
    Ok((name, est))
}

pub fn bound_settings_company(company_id: i64) -> Result<()> {
    let (_, est) = settings_company(company_id)?;
    let db = crate::queue::open()?;
    let allowed: bool = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM binding WHERE id=1 AND est=?)",
        [est],
        |row| row.get(0),
    )?;
    ensure!(
        allowed,
        "A instalação precisa estar vinculada a este estabelecimento."
    );
    Ok(())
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
#[cfg(windows)]
pub fn installer_setup_available() -> Result<bool> {
    let state = SharedState::new();
    state.init().map_err(anyhow::Error::msg)?;
    let database = state.db_path().map_err(anyhow::Error::msg)?;
    let conn = db::open_connection(&database).map_err(anyhow::Error::msg)?;
    Ok(conn.query_row(
        "SELECT EXISTS(SELECT 1 FROM usuarios WHERE master_user=1 AND senha_provisoria=1)
         AND NOT EXISTS(SELECT 1 FROM usuarios WHERE senha_provisoria=0)",
        [],
        |row| row.get(0),
    )?)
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
