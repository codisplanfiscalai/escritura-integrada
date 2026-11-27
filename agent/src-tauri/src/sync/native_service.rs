use anyhow::{ensure, Result};
use std::process::Command;

pub fn installed() -> Result<bool> {
    #[cfg(windows)]
    let out = Command::new("sc.exe")
        .args(["query", "EscrituraSync"])
        .output()?;
    #[cfg(target_os = "macos")]
    return Ok(std::path::Path::new(
        "/Library/LaunchDaemons/br.com.codisplan.escritura.sync.plist",
    )
    .is_file());
    #[cfg(target_os = "linux")]
    let out = Command::new("systemctl")
        .args(["--user", "is-enabled", "escritura-sync.service"])
        .output()?;
    #[cfg(not(target_os = "macos"))]
    Ok(out.status.success())
}
pub fn set(enabled: bool) -> Result<()> {
    #[cfg(target_os = "linux")]
    let out = if enabled {
        Command::new("/bin/sh")
            .args(["-c", include_str!("../../../packaging/install-linux.sh")])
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
        let install = include_str!("../../../packaging/install-windows.ps1")
            .lines()
            .filter(|l| !l.starts_with("#Requires"))
            .collect::<Vec<_>>()
            .join("\n");
        let script = if enabled {
            let sid = Command::new("powershell.exe")
                .args([
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value",
                ])
                .output()?;
            let account = std::str::from_utf8(&sid.stdout)?.trim();
            ensure!(
                sid.status.success()
                    && account.starts_with("S-1-")
                    && account[2..]
                        .bytes()
                        .all(|b| b.is_ascii_digit() || b == b'-'),
                "Conta Windows deste perfil indisponível."
            );
            format!("& {{\n{install}\n}} -Executable '{path}' -ExpectedSid '{account}'")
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
                include_str!("../../../packaging/install-macos.sh")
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

pub fn running() -> Result<bool> {
    #[cfg(target_os = "linux")]
    return Ok(Command::new("systemctl")
        .args(["--user", "is-active", "--quiet", "escritura-sync.service"])
        .status()?
        .success());
    #[cfg(windows)]
    return Ok(Command::new("powershell.exe").args(["-NoProfile","-NonInteractive","-Command","if ((Get-Service EscrituraSync -ErrorAction SilentlyContinue).Status -eq 'Running') {exit 0}; exit 1"]).status()?.success());
    #[cfg(target_os = "macos")]
    {
        let output = Command::new("/bin/launchctl")
            .args(["print", "system/br.com.codisplan.escritura.sync"])
            .output()?;
        Ok(output.status.success()
            && String::from_utf8_lossy(&output.stdout)
                .lines()
                .any(|line| line.trim() == "state = running"))
    }
}
pub fn account() -> Result<Option<String>> {
    #[cfg(windows)]
    {
        let out = Command::new("powershell.exe")
            .args([
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                r#"$s=Get-CimInstance Win32_Service -Filter "Name='EscrituraSync'" -ErrorAction Stop; if ($s) { [Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $s.StartName }"#,
            ])
            .output()?;
        ensure!(
            out.status.success(),
            "Não foi possível ler a conta do serviço EscrituraSync."
        );
        let name = std::str::from_utf8(&out.stdout)?.trim();
        Ok((!name.is_empty()).then(|| name.to_owned()))
    }
    #[cfg(not(windows))]
    Ok(None)
}

pub fn control(action: &str) -> Result<()> {
    ensure!(
        matches!(action, "start" | "stop" | "restart"),
        "Ação de serviço inválida"
    );
    #[cfg(target_os = "linux")]
    let output = Command::new("systemctl")
        .args(["--user", action, "escritura-sync.service"])
        .output()?;
    #[cfg(windows)]
    let output = {
        let verb = match action {
            "start" => "Start-Service",
            "stop" => "Stop-Service",
            _ => "Restart-Service",
        };
        let script=format!("$ErrorActionPreference='Stop'; $p=Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoProfile -NonInteractive -Command {verb} -Name EscrituraSync -ErrorAction Stop' -Wait -PassThru; exit $p.ExitCode");
        Command::new("powershell.exe")
            .args(["-NoProfile", "-Command", &script])
            .output()?
    };
    #[cfg(target_os = "macos")]
    let output = {
        let script=match action {
          "stop" => "if /bin/launchctl print system/br.com.codisplan.escritura.sync >/dev/null 2>&1; then /bin/launchctl bootout system/br.com.codisplan.escritura.sync; fi",
          "start" => "if /bin/launchctl print system/br.com.codisplan.escritura.sync >/dev/null 2>&1; then /bin/launchctl kickstart system/br.com.codisplan.escritura.sync; else /bin/launchctl bootstrap system /Library/LaunchDaemons/br.com.codisplan.escritura.sync.plist; fi",
          _ => "if /bin/launchctl print system/br.com.codisplan.escritura.sync >/dev/null 2>&1; then /bin/launchctl kickstart -k system/br.com.codisplan.escritura.sync; else /bin/launchctl bootstrap system /Library/LaunchDaemons/br.com.codisplan.escritura.sync.plist; fi"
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
                script,
            ])
            .output()?
    };
    ensure!(
        output.status.success(),
        "O sistema não concluiu a ação de serviço. {}",
        String::from_utf8_lossy(&output.stderr).trim()
    );
    Ok(())
}
