use crate::{access, instance, operations, queue};
use serde_json::{json, Value};
use std::{path::PathBuf, time::Duration};
use tauri::Emitter;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Manager,
};
fn check(admin: bool) -> Result<(), String> {
    access::guard(admin).map(|_| ()).map_err(|e| e.to_string())
}
fn rpc<T>(f: impl FnOnce(&mut rusqlite::Connection) -> anyhow::Result<T>) -> Result<T, String> {
    queue::open()
        .and_then(|mut db| f(&mut db))
        .map_err(|e| e.to_string())
}
#[tauri::command]
fn session_state() -> Result<Value, String> {
    rpc(|db| access::state(db))
}
#[tauri::command]
async fn sign_in(login: String, password: String, first: bool) -> Result<access::User, String> {
    tauri::async_runtime::spawn_blocking(move || {
        rpc(|db| {
            if first {
                access::create(db, &login, &password, true, true)?;
            }
            access::authenticate(db, &login, &password)
        })
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
fn sign_out() {
    access::lock();
}
#[tauri::command]
async fn accounts(
    action: String,
    login: String,
    password: String,
    old: String,
    enabled: bool,
    admin: bool,
) -> Result<Value, String> {
    check(action != "password")?;
    tauri::async_runtime::spawn_blocking(move || {
        rpc(|db| {
            match action.as_str() {
                "create" => access::create(db, &login, &password, admin, false)?,
                "enable" => access::enable_user(db, &login, enabled)?,
                "password" => {
                    access::change_password(db, &old, &password)?;
                    return Ok(json!({}));
                }
                "list" => {}
                _ => anyhow::bail!("Ação inválida"),
            }
            Ok(json!(access::users(db)?))
        })
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
fn local_settings(options: Option<crate::local_api::Options>) -> Result<Value, String> {
    check(true)?;
    rpc(|db| {
        if let Some(o) = options {
            crate::local_api::save(db, o)?;
        }
        crate::local_api::settings(db)
    })
}
#[tauri::command]
fn source_token(
    id: Option<i64>,
    name: String,
    channel: String,
    action: String,
) -> Result<Value, String> {
    check(true)?;
    rpc(|db| crate::local_api::credential(db, id, &name, &channel, &action))
}
#[tauri::command]
async fn native_service(enable: Option<bool>) -> Result<bool, String> {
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
async fn local_report(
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
async fn session_startup(enable: Option<bool>) -> Result<bool, String> {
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
async fn verify_binding(mut config: queue::Config) -> Result<queue::Binding, String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || queue::verify(&queue::open()?, &mut config))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())
}
#[tauri::command]
async fn configure(config: queue::Config) -> Result<(), String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || queue::configure(&mut queue::open()?, config))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())
}
#[tauri::command]
fn status() -> Result<serde_json::Value, String> {
    check(false)?;
    queue::open()
        .and_then(|db| queue::status(&db))
        .map_err(|e| e.to_string())
}
#[tauri::command]
async fn folder() -> Result<Option<String>, String> {
    check(true)?;
    Ok(rfd::AsyncFileDialog::new()
        .pick_folder()
        .await
        .map(|p| p.path().to_string_lossy().into_owned()))
}
#[tauri::command]
async fn enroll_update_key(fingerprint: String) -> Result<String, String> {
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
async fn install_update() -> Result<String, String> {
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
async fn configure_folders(dirs: Vec<PathBuf>, recursive: bool) -> Result<(), String> {
    check(true)?;
    tauri::async_runtime::spawn_blocking(move || {
        operations::folders(&mut queue::open()?, dirs, recursive)
    })
    .await
    .map_err(|e| e.to_string())?
    .map_err(|e| e.to_string())
}
#[tauri::command]
fn list_files(filter: String, term: String, page: u32) -> Result<serde_json::Value, String> {
    check(false)?;
    queue::open()
        .and_then(|db| operations::files(&db, &filter, &term, page))
        .map_err(|e| e.to_string())
}
#[tauri::command]
fn control(action: String, sha: Option<String>) -> Result<(), String> {
    check(true)?;
    queue::open()
        .and_then(|db| operations::control(&db, &action, sha.as_deref()))
        .map_err(|e| e.to_string())
}
#[tauri::command]
fn frontend_ready() -> Result<(), String> {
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

fn restore(app: &tauri::AppHandle) {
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
fn hide(app: &tauri::AppHandle) {
    access::lock();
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
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            session_state,
            sign_in,
            sign_out,
            accounts,
            local_settings,
            source_token,
            native_service,
            local_report,
            session_startup,
            verify_binding,
            configure,
            status,
            folder,
            configure_folders,
            list_files,
            control,
            enroll_update_key,
            install_update,
            frontend_ready
        ])
        .on_window_event(|window, e| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                api.prevent_close();
                hide(window.app_handle());
            }
        })
        .setup(|app| {
            let db = queue::open()?;
            db.execute(
                "INSERT OR REPLACE INTO panel VALUES(1,?,1,0)",
                [std::process::id()],
            )?;
            let restore_item =
                MenuItem::with_id(app, "restore", "Abrir Escritura Sync", true, None::<&str>)?;
            let scan = MenuItem::with_id(app, "scan", "Sincronizar agora", true, None::<&str>)?;
            let pause =
                MenuItem::with_id(app, "pause", "Pausar sincronização", true, None::<&str>)?;
            let resume =
                MenuItem::with_id(app, "resume", "Retomar sincronização", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Fechar painel", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&restore_item, &scan, &pause, &resume, &quit])?;
            let mut tray = TrayIconBuilder::with_id("main-tray")
                .tooltip("Escritura Sync")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        restore(tray.app_handle());
                    }
                })
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "restore" => restore(app),
                    "quit" => app.exit(0),
                    cmd => {
                        if access::guard(true).is_ok() {
                            let _ =
                                queue::open().and_then(|db| operations::control(&db, cmd, None));
                        } else {
                            restore(app);
                        }
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone())
            }
            tray.build(app)?;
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
        })
        .build(tauri::generate_context!())?
        .run(|_, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                let _ = queue::open().and_then(|db| {
                    Ok(db.execute("DELETE FROM panel WHERE pid=?", [std::process::id()])?)
                });
            }
        });
    Ok(())
}
