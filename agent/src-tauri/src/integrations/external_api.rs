use std::collections::BTreeMap;
use reqwest::blocking::Client;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{Map, Value};
use crate::{
    db::row_to_json_map,
    security::{decrypt_text, encrypt_text, machine_key},
};

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IntegrationModuleStatus {
    pub enabled: bool,
    pub status: String,
}

pub fn module_status() -> IntegrationModuleStatus {
    IntegrationModuleStatus {
        enabled: true,
        status: "available".to_string(),
    }
}

fn now() -> String {
    chrono::Utc::now().to_rfc3339()
}

fn get_str<'a>(payload: &'a Map<String, Value>, key: &str) -> Option<&'a str> {
    payload
        .get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
}

pub fn unassigned(conn: &Connection) -> Result<Vec<Value>, String> {
    let mut query = conn
        .prepare("SELECT id,nome FROM integration_configs WHERE empresa_id IS NULL ORDER BY nome")
        .map_err(|e| e.to_string())?;
    let rows = query
        .query_map([], |r| Ok(Value::Object(row_to_json_map(r)?)))
        .map_err(|e| e.to_string())?;
    rows.collect::<rusqlite::Result<_>>()
        .map_err(|e| e.to_string())
}

pub fn assign(conn: &Connection, company_id: i64, id: i64) -> Result<i64, String> {
    let tx = conn.unchecked_transaction().map_err(|e| e.to_string())?;
    if tx
        .execute(
            "UPDATE integration_configs SET empresa_id=? WHERE id=? AND empresa_id IS NULL",
            params![company_id, id],
        )
        .map_err(|e| e.to_string())?
        != 1
    {
        return Err("Integração já vinculada ou indisponível.".into());
    }
    tx.execute(
        "UPDATE integration_logs SET empresa_id=? WHERE integration_id=? AND empresa_id IS NULL",
        params![company_id, id],
    )
    .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(id)
}

pub fn list(conn: &Connection, company_id: i64) -> Result<Vec<Value>, String> {
    let mut stmt = conn.prepare("SELECT id,nome,tipo,base_url,metodo_padrao,headers_json,ambiente,status,timeout_seconds,retry_attempts,ultimo_erro,ultima_execucao_em,ativo FROM integration_configs WHERE empresa_id=? ORDER BY nome")
        .map_err(|err| err.to_string())?;
    let rows = stmt
        .query_map([company_id], |row| Ok(Value::Object(row_to_json_map(row)?)))
        .map_err(|err| err.to_string())?;
    rows.collect::<rusqlite::Result<_>>()
        .map_err(|err| err.to_string())
}

pub fn save(
    conn: &Connection,
    company_id: i64,
    payload: &Map<String, Value>,
) -> Result<i64, String> {
    let id = payload.get("id").and_then(Value::as_i64);
    let nome =
        get_str(payload, "nome").ok_or_else(|| "Informe o nome da integração.".to_string())?;
    let base_url = get_str(payload, "base_url")
        .ok_or_else(|| "Informe a URL base da integração.".to_string())?;
    let tipo = get_str(payload, "tipo").unwrap_or("rest");
    let metodo = get_str(payload, "metodo_padrao").unwrap_or("GET");
    let headers_json = payload
        .get("headers")
        .or_else(|| payload.get("headers_json"))
        .map(Value::to_string);
    let ambiente = get_str(payload, "ambiente").unwrap_or("production");
    let status = get_str(payload, "status").unwrap_or("inactive");
    let timeout = payload
        .get("timeout_seconds")
        .and_then(Value::as_i64)
        .unwrap_or(30);
    let retries = payload
        .get("retry_attempts")
        .and_then(Value::as_i64)
        .unwrap_or(0);
    let ativo = payload
        .get("ativo")
        .and_then(Value::as_bool)
        .unwrap_or(true) as i64;
    let token = get_str(payload, "token").map(|v| encrypt_text(&machine_key(), v));
    let now = now();

    let values = params![
        company_id,
        nome,
        tipo,
        base_url,
        metodo,
        headers_json,
        ambiente,
        status,
        timeout,
        retries,
        ativo,
        now,
        token,
        id
    ];
    if let Some(id) = id {
        let count = conn.execute(
            "UPDATE integration_configs SET nome=?2,tipo=?3,base_url=?4,metodo_padrao=?5,headers_json=?6,ambiente=?7,status=?8,timeout_seconds=?9,retry_attempts=?10,ativo=?11,updated_at=?12,token_encrypted=COALESCE(?13,token_encrypted) WHERE empresa_id=?1 AND id=?14", values
        ).map_err(|err| err.to_string())?;
        if count != 1 {
            return Err("Integração não encontrada nesta empresa.".into());
        }
        Ok(id)
    } else {
        conn.execute("INSERT INTO integration_configs(empresa_id,nome,tipo,base_url,metodo_padrao,headers_json,ambiente,status,timeout_seconds,retry_attempts,ativo,created_at,updated_at,token_encrypted) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?12,?13)", &values[..13])
            .map_err(|err| err.to_string())?;
        Ok(conn.last_insert_rowid())
    }
}

pub fn remove(conn: &Connection, company_id: i64, id: i64) -> Result<bool, String> {
    conn.execute(
        "DELETE FROM integration_configs WHERE empresa_id=? AND id=?",
        params![company_id, id],
    )
    .map(|n| n == 1)
    .map_err(|err| err.to_string())
}

pub fn logs(conn: &Connection, company_id: i64, id: Option<i64>) -> Result<Vec<Value>, String> {
    let mut stmt = conn.prepare("SELECT id,integration_id,method,url,status_code,success,duration_ms,error_message,created_at FROM integration_logs WHERE empresa_id=?1 AND (?2 IS NULL OR integration_id=?2) ORDER BY id DESC LIMIT 200")
        .map_err(|err| err.to_string())?;
    let rows = stmt
        .query_map(params![company_id, id], |row| {
            Ok(Value::Object(row_to_json_map(row)?))
        })
        .map_err(|err| err.to_string())?;
    rows.collect::<rusqlite::Result<_>>()
        .map_err(|err| err.to_string())
}

pub fn test(
    conn: &Connection,
    company_id: i64,
    id: i64,
) -> Result<BTreeMap<String, Value>, String> {
    let row = conn.query_row(
        "SELECT base_url, metodo_padrao, headers_json, token_encrypted, timeout_seconds FROM integration_configs WHERE id=?1 AND empresa_id=?2",
        params![id, company_id],
        |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, Option<String>>(2)?,
                row.get::<_, Option<String>>(3)?,
                row.get::<_, i64>(4)?,
            ))
        },
    )
    .optional()
    .map_err(|err| format!("Falha ao localizar integração: {err}"))?
    .ok_or_else(|| "Integração não encontrada.".to_string())?;
    let (url, method, headers_json, token_encrypted, timeout) = row;
    let started = std::time::Instant::now();
    let client = Client::builder()
        .timeout(std::time::Duration::from_secs(timeout.max(1) as u64))
        .build()
        .map_err(|err| format!("Falha ao criar cliente HTTP: {err}"))?;
    let mut request = match method.to_ascii_uppercase().as_str() {
        "POST" => client.post(&url),
        "PUT" => client.put(&url),
        "PATCH" => client.patch(&url),
        "DELETE" => client.delete(&url),
        _ => client.get(&url),
    };
    if let Some(raw) = headers_json.as_deref() {
        if let Ok(Value::Object(map)) = serde_json::from_str::<Value>(raw) {
            for (key, value) in map {
                if let Some(v) = value.as_str() {
                    request = request.header(key, v);
                }
            }
        }
    }
    if let Some(cipher) = token_encrypted.as_deref() {
        if let Ok(token) = decrypt_text(&machine_key(), cipher) {
            if !token.trim().is_empty() {
                request = request.bearer_auth(token);
            }
        }
    }
    let response = request.send();
    let duration = started.elapsed().as_millis() as i64;
    let (success, status_code, error_message) = match response {
        Ok(resp) => (
            resp.status().is_success(),
            Some(resp.status().as_u16() as i64),
            None,
        ),
        Err(err) => (false, None, Some(err.to_string())),
    };
    let created = now();
    conn.execute(
        "INSERT INTO integration_logs (integration_id, method, url, status_code, success, duration_ms, error_message, created_at, empresa_id) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9)",
        params![
            id,
            method,
            url,
            status_code,
            success as i64,
            duration,
            error_message,
            created,
            company_id
        ]
    ).map_err(|err| format!("Falha ao registrar log de integração: {err}"))?;
    conn.execute(
        "UPDATE integration_configs SET status=?1, ultimo_erro=?2, ultima_execucao_em=?3, updated_at=?3 WHERE id=?4 AND empresa_id=?5",
        params![
            if success { "active" } else { "error" },
            error_message,
            created,
            company_id,
            id, company_id
        ]
    ).map_err(|err| format!("Falha ao atualizar status da integração: {err}"))?;
    let mut out = BTreeMap::new();
    out.insert("success".to_string(), Value::Bool(success));
    out.insert(
        "status_code".to_string(),
        status_code.map(Value::from).unwrap_or(Value::Null),
    );
    out.insert("duration_ms".to_string(), Value::from(duration));
    out.insert(
        "error_message".to_string(),
        error_message.map(Value::from).unwrap_or(Value::Null),
    );
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn scopes_existing_credentials_and_logs_by_company() {
        let root = std::env::temp_dir().join(format!("sync-integrations-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir(&root).unwrap();
        let path = root.join("core.db");
        crate::migrations::migrate(&path).unwrap();
        let db = crate::db::open_connection(&path).unwrap();
        db.execute_batch("INSERT INTO empresas(id,nome,documento,created_at,updated_at) VALUES(459,'Fictícia A','11222333000181','a','a'),(460,'Fictícia B','11222333000262','a','a')").unwrap();
        let mut input =
            json!({"nome":"ERP","base_url":"https://example.invalid","token":"valor-sintetico"});
        let id = save(&db, 459, input.as_object().unwrap()).unwrap();
        input["id"] = json!(id);
        input["token"] = json!("");
        assert!(save(&db, 460, input.as_object().unwrap()).is_err());
        assert!(!remove(&db, 460, id).unwrap());
        assert!(test(&db, 460, id).is_err());
        let secret: String = db
            .query_row(
                "SELECT token_encrypted FROM integration_configs WHERE id=?",
                [id],
                |r| r.get(0),
            )
            .unwrap();
        save(&db, 459, input.as_object().unwrap()).unwrap();
        assert_ne!(secret, "valor-sintetico");
        assert!(!json!(list(&db, 459).unwrap()).to_string().contains(&secret));
        db.execute(
            "INSERT INTO integration_logs(integration_id,empresa_id,created_at) VALUES(?,459,'a')",
            [id],
        )
        .unwrap();
        assert!(list(&db, 460).unwrap().is_empty());
        assert!(logs(&db, 460, Some(id)).unwrap().is_empty());
        db.execute(
            "UPDATE integration_configs SET empresa_id=NULL WHERE id=?",
            [id],
        )
        .unwrap();
        db.execute(
            "UPDATE integration_logs SET empresa_id=NULL WHERE integration_id=?",
            [id],
        )
        .unwrap();
        assert_eq!(unassigned(&db).unwrap().len(), 1);
        let queue = Connection::open(root.join("fila.db")).unwrap();
        queue.execute_batch("CREATE TABLE binding(id INTEGER PRIMARY KEY,est TEXT);INSERT INTO binding VALUES(1,'11222333000181')").unwrap();
        crate::storage_contract::legacy_accounts::scope_integrations(&path, &root).unwrap();
        crate::storage_contract::legacy_accounts::scope_integrations(&path, &root).unwrap();
        assert_eq!(logs(&db, 459, Some(id)).unwrap().len(), 1);
        assert_eq!(list(&db, 459).unwrap().len(), 1);
        assert_eq!(
            db.query_row(
                "SELECT token_encrypted FROM integration_configs WHERE id=?",
                [id],
                |r| r.get::<_, String>(0)
            )
            .unwrap(),
            secret
        );
        assert!(assign(&db, 460, id).is_err());
        drop(db);
        drop(queue);
        std::fs::remove_dir_all(root).unwrap();
    }
}
