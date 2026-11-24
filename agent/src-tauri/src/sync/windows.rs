use std::{ffi::OsString, process::Command, sync::mpsc, time::Duration};
use windows_service::{
    define_windows_service,
    service::{
        ServiceControl, ServiceControlAccept, ServiceExitCode, ServiceState, ServiceStatus,
        ServiceType,
    },
    service_control_handler::{self, ServiceControlHandlerResult},
    service_dispatcher,
};
define_windows_service!(service_entry, service_main);
pub fn run() -> anyhow::Result<()> {
    Ok(service_dispatcher::start("EscrituraSync", service_entry)?)
}
fn service_main(_: Vec<OsString>) {
    if let Err(e) = serve() {
        eprintln!("{e}")
    }
}
fn serve() -> anyhow::Result<()> {
    let (tx, rx) = mpsc::channel();
    let handle = service_control_handler::register("EscrituraSync", move |cmd| match cmd {
        ServiceControl::Stop | ServiceControl::Shutdown => {
            let _ = tx.send(());
            ServiceControlHandlerResult::NoError
        }
        ServiceControl::Interrogate => ServiceControlHandlerResult::NoError,
        _ => ServiceControlHandlerResult::NotImplemented,
    })?;
    let state = |current_state| ServiceStatus {
        service_type: ServiceType::OWN_PROCESS,
        current_state,
        controls_accepted: ServiceControlAccept::STOP | ServiceControlAccept::SHUTDOWN,
        exit_code: ServiceExitCode::Win32(0),
        checkpoint: 0,
        wait_hint: Duration::default(),
        process_id: None,
    };
    let mut child = Command::new(std::env::current_exe()?)
        .arg("--service")
        .spawn()?;
    handle.set_service_status(state(ServiceState::Running))?;
    while rx.recv_timeout(Duration::from_secs(1)).is_err() && child.try_wait()?.is_none() {}
    // Termina a árvore do supervisor e o worker antes de confirmar a parada.
    if child.try_wait()?.is_none() {
        let _ = Command::new("taskkill")
            .args(["/T", "/F", "/PID", &child.id().to_string()])
            .status();
    }
    let _ = child.wait();
    handle.set_service_status(state(ServiceState::Stopped))?;
    Ok(())
}
