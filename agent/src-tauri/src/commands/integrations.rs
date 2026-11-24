use crate::{
    app_state::SharedState, db::open_connection, identity,
    integrations::external_api as integrations,
};
use rusqlite::Connection;
use serde_json::{Map, Value};
use std::collections::BTreeMap;
use tauri::State;

fn company_db(state: &SharedState, company_id: i64) -> Result<Connection, String> {
    identity::settings_company(company_id).map_err(|e| e.to_string())?;
    open_connection(&state.db_path()?)
}
#[tauri::command]
pub fn integration_list(
    state: State<'_, SharedState>,
    company_id: i64,
    unassigned: Option<bool>,
) -> Result<Vec<Value>, String> {
    let db = company_db(&state, company_id)?;
    if unassigned == Some(true) {
        if identity::company_reader(&db)
            .map_err(|e| e.to_string())?
            .is_some()
        {
            return Err("Acesso restrito ao usuário master.".into());
        }
        return integrations::unassigned(&db);
    }
    integrations::list(&db, company_id)
}
#[tauri::command]
pub fn integration_save(
    state: State<'_, SharedState>,
    company_id: i64,
    payload: Map<String, Value>,
) -> Result<i64, String> {
    let db = company_db(&state, company_id)?;
    if payload.get("assign_legacy").and_then(Value::as_bool) == Some(true) {
        if identity::company_reader(&db)
            .map_err(|e| e.to_string())?
            .is_some()
        {
            return Err("Acesso restrito ao usuário master.".into());
        }
        return integrations::assign(
            &db,
            company_id,
            payload
                .get("id")
                .and_then(Value::as_i64)
                .ok_or("Identificador ausente")?,
        );
    }
    integrations::save(&db, company_id, &payload)
}
#[tauri::command]
pub fn integration_test(
    state: State<'_, SharedState>,
    company_id: i64,
    id: i64,
) -> Result<BTreeMap<String, Value>, String> {
    integrations::test(&company_db(&state, company_id)?, company_id, id)
}
#[tauri::command]
pub fn integration_delete(
    state: State<'_, SharedState>,
    company_id: i64,
    id: i64,
) -> Result<bool, String> {
    integrations::remove(&company_db(&state, company_id)?, company_id, id)
}
#[tauri::command]
pub fn integration_logs(
    state: State<'_, SharedState>,
    company_id: i64,
    integration_id: Option<i64>,
) -> Result<Vec<Value>, String> {
    integrations::logs(&company_db(&state, company_id)?, company_id, integration_id)
}
