#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    let command = std::env::args().nth(1);
    if command.is_none()
        || matches!(
            command.as_deref(),
            Some(
                "--panel"
                    | "--pair"
                    | "--installer-bind"
                    | "--create-admin"
                    | "--worker"
                    | "--service"
                    | "--session-service"
                    | "--windows-service"
                    | "--status"
                    | "--health"
                    | "--hide-panel"
                    | "--close-panel"
                    | "--trust-update-key"
                    | "--update"
                    | "--source"
                    | "--local-settings"
            )
        )
    {
        if let Err(error) = template_app_tauri_lib::sync_runner::run() {
            eprintln!("{error}");
            std::process::exit(1);
        }
        return;
    }
    let args = template_app_tauri_lib::cli::args::CliArgs::parse();
    if template_app_tauri_lib::cli::runner::should_run_without_tauri(&args) {
        if let Err(err) = template_app_tauri_lib::cli::runner::run(args) {
            eprintln!("{err}");
            std::process::exit(1);
        }
        return;
    }
    #[cfg(feature = "desktop")]
    if let Err(error) = template_app_tauri_lib::sync_runner::panel() {
        eprintln!("{error}");
        std::process::exit(1);
    }

    #[cfg(not(feature = "desktop"))]
    {
        eprintln!(
            "O modo desktop exige a feature Cargo 'desktop'. Use --headless, --cli ou --worker."
        );
        std::process::exit(2);
    }
}
