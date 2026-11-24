use crate::{identity, instance, operations, queue};
use serde_json::{json, Value};
use std::{path::PathBuf, time::Duration};
use tauri::Emitter;
use tauri::Manager;
fn check(admin: bool) -> Result<(), String> {
    identity::guard(if admin { "config:manage" } else { "sync:view" }).map_err(|e| e.to_string())
}
fn rpc<T>(f: impl FnOnce(&mut rusqlite::Connection) -> anyhow::Result<T>) -> Result<T, String> {
    queue::open()
        .and_then(|mut db| f(&mut db))
        .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) fn local_settings(options: Option<crate::local_api::Options>) -> Result<Value, String> {
    check(true)?;
    rpc(|db| {
        if let Some(o) = options {
            crate::local_api::save(db, o)?;
        }
        crate::local_api::settings(db)
    })
}
#[tauri::command]
pub(crate) fn source_token(
    id: Option<i64>,
    name: String,
    channel: String,
    action: String,
) -> Result<Value, String> {
    check(true)?;
    rpc(|db| crate::local_api::credential(db, id, &name, &channel, &action))
}
#[tauri::command]
pub(crate) async fn native_service(enable: Option<bool>) -> Result<bool, String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || -> anyhow::Result<bool> {
        if let Some(e) = enable {
            crate::native_service::set(e)?;
        }
        crate::native_service::installed()
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) async fn local_report(
    period: String,
    document: Option<String>,
    analysis: bool,
) -> Result<Value, String> {
    check(false)?;
    tauri::async_runtime::spawn_blocking(move || {
        rpc(|db| match document {
            Some(sha) => crate::documents::preview(db, &sha),
            None if analysis => crate::documents::summary(db, &period),
            None => crate::documents::report(db, &period),
        })
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
pub(crate) async fn session_startup(enable: Option<bool>) -> Result<bool, String> {
    check(enable.is_some())?;
    tauri::async_runtime::spawn_blocking(move || -> anyhow::Result<bool> {
        if let Some(enable) = enable {
            crate::startup::set(enable)?;
        }
        crate::startup::enabled()
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) async fn verify_binding(mut config: queue::Config) -> Result<queue::Binding, String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || queue::verify(&queue::open()?, &mut config))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) async fn configure(config: queue::Config) -> Result<(), String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || queue::configure(&mut queue::open()?, config))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) fn status() -> Result<serde_json::Value, String> {
    check(false)?;
    queue::open()
        .and_then(|db| queue::status(&db))
        .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) async fn folder() -> Result<Option<String>, String> {
    check(true)?;
    Ok(rfd::AsyncFileDialog::new()
        .pick_folder()
        .await
        .map(|p| p.path().to_string_lossy().into_owned()))
}
#[tauri::command]
pub(crate) async fn enroll_update_key(fingerprint: String) -> Result<String, String> {
    check(true)?;
    let Some(file) = rfd::AsyncFileDialog::new()
        .set_title("Selecionar a chave pública Ed25519")
        .pick_file()
        .await
    else {
        return Ok("Cadastro cancelado.".into());
    };
    tauri::async_runtime::spawn_blocking(move || {
        crate::update::trust_key(file.path(), &fingerprint)
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())?;
    Ok("Chave de atualização conferida e fixada para esta instalação.".into())
}
#[tauri::command]
pub(crate) async fn install_update() -> Result<String, String> {
    check(true)?;
    let Some(package) = rfd::AsyncFileDialog::new()
        .set_title("Selecionar executável do agente")
        .pick_file()
        .await
    else {
        return Ok("Atualização cancelada.".into());
    };
    let Some(manifest) = rfd::AsyncFileDialog::new()
        .set_title("Selecionar manifesto assinado")
        .add_filter("Manifesto", &["json"])
        .pick_file()
        .await
    else {
        return Ok("Atualização cancelada.".into());
    };
    tauri::async_runtime::spawn_blocking(move || {
        crate::update::stage(package.path(), manifest.path())
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())?;
    Ok("Atualização verificada. O serviço retomará a fila.".into())
}
#[tauri::command]
pub(crate) async fn configure_folders(dirs: Vec<PathBuf>, recursive: bool) -> Result<(), String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || {
        operations::folders(&mut queue::open()?, dirs, recursive)
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) fn list_files(
    filter: String,
    term: String,
    page: u32,
) -> Result<serde_json::Value, String> {
    check(false)?;
    queue::open()
        .and_then(|db| operations::files(&db, &filter, &term, page))
        .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) fn control(action: String, sha: Option<String>) -> Result<(), String> {
    check(true)?;
    queue::open()
        .and_then(|db| operations::control(&db, &action, sha.as_deref()))
        .map_err(|e| e.to_string())
}
#[tauri::command]
pub(crate) fn frontend_ready() -> Result<(), String> {
    queue::open()
        .and_then(|db| {
            Ok(db.execute(
                "INSERT OR REPLACE INTO frontend VALUES(1,?)",
                [std::process::id()],
            )?)
        })
        .map(|_| ())
        .map_err(|e| e.to_string())
}

pub(crate) fn restore(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        if window.show().is_ok() && window.unminimize().is_ok() {
            let _ = window.set_focus();
            let _ = queue::open().and_then(|db| {
                Ok(db.execute(
                    "UPDATE panel SET visible=1,activations=activations+1 WHERE id=1",
                    [],
                )?)
            });
        }
    }
}
pub(crate) fn hide(app: &tauri::AppHandle) {
    identity::lock();
    let _ = app.emit("session-locked", ());
    if let Some(window) = app.get_webview_window("main") {
        if window.hide().is_ok() {
            let _ = queue::open()
                .and_then(|db| Ok(db.execute("UPDATE panel SET visible=0 WHERE id=1", [])?));
        }
    }
}
pub fn run(resolve_update: bool) -> anyhow::Result<()> {
    let Some(_lock) = instance::acquire("panel")? else {
        return instance::signal("restore.request");
    };
    // Decide a versão sob a mesma trava, antes de qualquer acesso concorrente ao SQLite.
    if resolve_update {
        if let Some(binary) = crate::update::updated_binary()? {
            let mut start = std::process::Command::new(binary);
            start
                .arg("--panel")
                .env("ESCRITURA_SYNC_LAUNCHER", std::env::current_exe()?);
            drop(_lock);
            start.spawn()?;
            return Ok(());
        }
    }
    instance::take("close.request");
    instance::take("hide.request");
    crate::run();
    Ok(())
}
pub(crate) fn start_panel(app: &tauri::App) -> anyhow::Result<()> {
    let db = queue::open()?;
    db.execute(
        "INSERT OR REPLACE INTO panel VALUES(1,?,1,0)",
        [std::process::id()],
    )?;
    let handle = app.handle().clone();
    let dir = queue::directory()?;
    std::thread::Builder::new()
        .name("ativacao-do-painel".into())
        .spawn(move || loop {
            for action in ["close", "hide", "restore"] {
                if std::fs::remove_file(dir.join(format!("{action}.request"))).is_ok() {
                    let app = handle.clone();
                    let _ = handle.run_on_main_thread(move || match action {
                        "close" => app.exit(0),
                        "hide" => hide(&app),
                        _ => restore(&app),
                    });
                }
            }
            std::thread::sleep(Duration::from_millis(250));
        })?;
    instance::start_background()?;
    Ok(())
}
pub(crate) fn cleanup() {
    identity::lock();
    let _ = queue::open()
        .and_then(|db| Ok(db.execute("DELETE FROM panel WHERE pid=?", [std::process::id()])?));
}
