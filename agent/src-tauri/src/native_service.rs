use anyhow::{ensure, Result};
use std::process::Command;

pub fn installed() -> Result<bool> {
    #[cfg(windows)]
    let out = Command::new("sc.exe")
        .args(["query", "EscrituraSync"])
        .output()?;
    #[cfg(target_os = "macos")]
    let out = Command::new("/bin/launchctl")
        .args(["print", "system/br.com.codisplan.escritura.sync"])
        .output()?;
    #[cfg(target_os = "linux")]
    let out = Command::new("systemctl")
        .args(["--user", "is-enabled", "escritura-sync.service"])
        .output()?;
    Ok(out.status.success())
}
pub fn set(enabled: bool) -> Result<()> {
    #[cfg(target_os = "linux")]
    let out = if enabled {
        Command::new("/bin/sh")
            .args(["-c", include_str!("../../packaging/install-linux.sh")])
            .env("ESCRITURA_SYNC_EXECUTABLE", crate::startup::launcher()?)
            .output()?
    } else {
        Command::new("systemctl")
            .args(["--user", "disable", "--now", "escritura-sync.service"])
            .output()?
    };
    #[cfg(windows)]
    let out = {
        use base64::{engine::general_purpose::STANDARD, Engine};
        let path = crate::startup::launcher()?
            .to_string_lossy()
            .replace('\'', "''");
        let install = include_str!("../../packaging/install-windows.ps1")
            .lines()
            .filter(|l| !l.starts_with("#Requires"))
            .collect::<Vec<_>>()
            .join("\n");
        let script = if enabled {
            format!("& {{\n{install}\n}} -Executable '{path}'")
        } else {
            format!("$ErrorActionPreference='Stop'; $s=Get-CimInstance Win32_Service -Filter \"Name='EscrituraSync'\"; if ($s.PathName -ne ('\"'+'{path}'+'\" --windows-service')) {{throw 'Serviço de outra instalação'}}; Stop-Service EscrituraSync; sc.exe delete EscrituraSync; exit $LASTEXITCODE")
        };
        let code = STANDARD.encode(
            script
                .encode_utf16()
                .flat_map(u16::to_le_bytes)
                .collect::<Vec<_>>(),
        );
        Command::new("powershell.exe").args(["-NoProfile","-Command",&format!("$ErrorActionPreference='Stop'; $p=Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoProfile -EncodedCommand {code}' -Wait -PassThru; exit $p.ExitCode")]).output()?
    };
    #[cfg(target_os = "macos")]
    let out = {
        let user = Command::new("/usr/bin/id").arg("-un").output()?;
        let user = std::str::from_utf8(&user.stdout)?.trim();
        ensure!(
            !user.is_empty()
                && user
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b)),
            "Conta macOS inválida"
        );
        let script = if enabled {
            format!(
                "export SUDO_USER='{user}'\n{}",
                include_str!("../../packaging/install-macos.sh")
            )
        } else {
            format!("set -eu\np=/Library/LaunchDaemons/br.com.codisplan.escritura.sync.plist\ntest \"$(/usr/bin/plutil -extract UserName raw -o - \"$p\")\" = '{user}'\n/bin/launchctl bootout system/br.com.codisplan.escritura.sync\n/bin/rm \"$p\"")
        };
        Command::new("/usr/bin/osascript")
            .args([
                "-e",
                "on run argv",
                "-e",
                "do shell script (item 1 of argv) with administrator privileges",
                "-e",
                "end run",
                "--",
                &script,
            ])
            .output()?
    };
    ensure!(
        out.status.success(),
        "O sistema operacional não concluiu a alteração do serviço. {}",
        String::from_utf8_lossy(&out.stderr).trim()
    );
    Ok(())
}
