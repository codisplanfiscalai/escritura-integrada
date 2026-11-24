use crate::queue;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Manager,
};
#[tauri::command]
async fn configure(config: queue::Config) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || queue::configure(&mut queue::open()?, config))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())
}
#[tauri::command]
fn status() -> Result<serde_json::Value, String> {
    queue::open()
        .and_then(|db| queue::status(&db))
        .map_err(|e| e.to_string())
}
#[tauri::command]
async fn folder() -> Option<String> {
    rfd::AsyncFileDialog::new()
        .pick_folder()
        .await
        .map(|p| p.path().to_string_lossy().into_owned())
}
#[tauri::command]
async fn enroll_update_key(fingerprint: String) -> Result<String, String> {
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
pub fn run() -> anyhow::Result<()> {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            configure,
            status,
            folder,
            enroll_update_key,
            install_update
        ])
        .on_window_event(|w, e| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                api.prevent_close();
                let _ = w.hide();
            }
        })
        .setup(|app| {
            let restore =
                MenuItem::with_id(app, "restore", "Abrir Escritura Sync", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Fechar painel", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&restore, &quit])?;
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
                        if let Some(w) = tray.app_handle().get_webview_window("main") {
                            let _ = w.show();
                            let _ = w.set_focus();
                        }
                    }
                })
                .on_menu_event(|app, event| {
                    if event.id().as_ref() == "quit" {
                        app.exit(0)
                    } else if let Some(w) = app.get_webview_window("main") {
                        let _ = w.show();
                        let _ = w.set_focus();
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone())
            }
            tray.build(app)?;
            Ok(())
        })
        .run(tauri::generate_context!())?;
    Ok(())
}
