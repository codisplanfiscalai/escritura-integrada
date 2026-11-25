//! Travas mantidas pelo kernel. Os arquivos permanecem após sair; a posse termina com o processo.
use crate::queue::directory;
use anyhow::{Context, Result};
use std::{
    fs::{self, File, OpenOptions, TryLockError},
    path::Path,
    time::Duration,
};

pub fn acquire_at(directory: &Path, role: &str) -> Result<Option<File>> {
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(directory.join(format!("{role}.lock")))?;
    match file.try_lock() {
        Ok(()) => Ok(Some(file)),
        Err(TryLockError::WouldBlock) => Ok(None),
        Err(TryLockError::Error(e)) => Err(e.into()),
    }
}
pub fn acquire(role: &str) -> Result<Option<File>> {
    acquire_at(&directory()?, role)
}
#[cfg(feature = "desktop")]
pub fn acquire_panel_or_restore() -> Result<Option<File>> {
    let dir = directory()?;
    if let Some(owner) = acquire_at(&dir, "panel")? {
        return Ok(Some(owner));
    }

    let request = dir.join("restore.request");
    fs::write(&request, [])?;
    // A janela existente consome o aviso. Se caiu durante a abertura, o novo processo
    // assume assim que o sistema operacional liberar a trava da instância anterior.
    for _ in 0..100 {
        if let Some(owner) = acquire_at(&dir, "panel")? {
            return Ok(Some(owner));
        }
        if !request.try_exists()? {
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    Ok(None)
}

pub fn signal(name: &str) -> Result<()> {
    fs::write(directory()?.join(name), []).context("Não foi possível avisar o agente em execução")
}
pub fn take(name: &str) -> bool {
    directory().is_ok_and(|d| fs::remove_file(d.join(name)).is_ok())
}

pub fn supervisor_guards(session: bool) -> Result<Option<Vec<File>>> {
    if session {
        return Ok(acquire("supervisor")?.map(|guard| vec![guard]));
    }
    let Some(native) = acquire("native-service")? else {
        return Ok(None);
    };
    loop {
        if let Some(owner) = acquire("supervisor")? {
            take("native.request");
            return Ok(Some(vec![native, owner]));
        }
        // O serviço de boot assume uma sessão iniciada pela bandeja. Nunca disputa a fila.
        signal("native.request")?;
        std::thread::sleep(Duration::from_millis(250));
    }
}

#[cfg(feature = "desktop")]
pub fn start_background() -> Result<()> {
    let mut command = std::process::Command::new(crate::startup::launcher()?);
    command
        .arg("--session-service")
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    command.spawn()?;
    Ok(())
}
pub fn owner_matches(owner: Option<&str>) -> bool {
    owner.is_none_or(|expected| {
        directory()
            .and_then(|d| Ok(fs::read_to_string(d.join("worker.owner"))?))
            .is_ok_and(|s| s == expected)
    })
}
pub fn new_owner() -> Result<String> {
    let owner = format!(
        "{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)?
            .as_nanos()
    );
    fs::write(directory()?.join("worker.owner"), owner.as_bytes())?;
    Ok(owner)
}
#[cfg(test)]
mod tests {
    #[test]
    fn kernel_releases_lock_with_handle() {
        let dir = std::env::temp_dir();
        let name = format!("escritura-lock-test-{}", std::process::id());
        let guard = super::acquire_at(&dir, &name).unwrap().unwrap();
        assert!(super::acquire_at(&dir, &name).unwrap().is_none());
        drop(guard);
        assert!(super::acquire_at(&dir, &name).unwrap().is_some());
        let _ = std::fs::remove_file(dir.join(format!("{name}.lock")));
    }
}
