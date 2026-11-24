//! Arranque da sessão do usuário. O serviço de boot possui prioridade sobre a sessão.
use anyhow::{ensure, Context, Result};
#[cfg(windows)]
use std::process::Command;
use std::{fs, path::PathBuf};

pub fn launcher() -> Result<PathBuf> {
    if let Some(path) = std::env::var_os("ESCRITURA_SYNC_LAUNCHER") {
        return Ok(PathBuf::from(path));
    }
    Ok(std::env::current_exe()?)
}

#[cfg(windows)]
const RUN_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";

#[cfg(unix)]
fn entry() -> Result<PathBuf> {
    #[cfg(target_os = "macos")]
    return Ok(dirs::home_dir()
        .context("Conta indisponível")?
        .join("Library/LaunchAgents/br.com.codisplan.escritura.sync.session.plist"));
    #[cfg(not(target_os = "macos"))]
    return Ok(dirs::config_dir()
        .context("Pasta de configuração indisponível")?
        .join("autostart/escritura-sync.desktop"));
}

pub fn enabled() -> Result<bool> {
    #[cfg(windows)]
    {
        Ok(Command::new("reg.exe")
            .args(["query", RUN_KEY, "/v", "EscrituraSync"])
            .output()?
            .status
            .success())
    }
    #[cfg(unix)]
    {
        Ok(entry()?.is_file())
    }
}

pub fn set(enable: bool) -> Result<()> {
    let binary = launcher()?;
    let exe = binary.to_str().context("Nome de executável inválido")?;
    ensure!(
        !exe.contains(['\n', '\r', '\0']),
        "Nome de executável inválido"
    );
    #[cfg(windows)]
    {
        let value = format!("\"{exe}\" --session-service");
        let mut command = Command::new("reg.exe");
        if enable {
            command.args([
                "add",
                RUN_KEY,
                "/v",
                "EscrituraSync",
                "/t",
                "REG_SZ",
                "/d",
                &value,
                "/f",
            ]);
        } else if enabled()? {
            command.args(["delete", RUN_KEY, "/v", "EscrituraSync", "/f"]);
        } else {
            return Ok(());
        }
        ensure!(
            command.output()?.status.success(),
            "O Windows recusou a alteração de início de sessão"
        );
    }
    #[cfg(unix)]
    {
        let path = entry()?;
        if !enable {
            if path.is_file() {
                fs::remove_file(path)?;
            }
            return Ok(());
        }
        fs::create_dir_all(path.parent().context("Caminho de inicialização inválido")?)?;
        #[cfg(target_os = "macos")]
        let body = {
            let escaped = exe
                .replace('&', "&amp;")
                .replace('<', "&lt;")
                .replace('>', "&gt;");
            format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<plist version=\"1.0\"><dict><key>Label</key><string>br.com.codisplan.escritura.sync.session</string><key>ProgramArguments</key><array><string>{escaped}</string><string>--session-service</string></array><key>RunAtLoad</key><true/></dict></plist>\n")
        };
        #[cfg(not(target_os = "macos"))]
        let body = {
            let mut escaped = String::new();
            for c in exe.chars() {
                match c {
                    '%' => escaped.push_str("%%"),
                    '\\' | '"' | '$' | '`' => {
                        escaped.push('\\');
                        escaped.push(c)
                    }
                    _ => escaped.push(c),
                }
            }
            let field = escaped.replace('\\', "\\\\");
            format!("[Desktop Entry]\nType=Application\nName=Escritura Sync\nExec=\"{field}\" --session-service\nTerminal=false\n")
        };
        let temp = path.with_extension(format!("{}.tmp", std::process::id()));
        fs::write(&temp, body)?;
        fs::rename(temp, path)?;
    }
    Ok(())
}
