#![cfg_attr(all(windows, feature = "desktop"), windows_subsystem = "windows")]
#[cfg(feature = "desktop")]
mod desktop;
mod queue;
mod update;
#[cfg(windows)]
mod windows;
use anyhow::Result;
use std::{env, thread, time::Duration};
fn main() -> Result<()> {
    let args: Vec<String> = env::args().collect();
    match args.get(1).map(String::as_str) {
        Some("--pair") => {
            let cfg = serde_json::from_reader(std::io::stdin().lock())?;
            queue::configure(&mut queue::open()?, cfg)
        }
        Some("--worker") => {
            let db = queue::open()?;
            let http = queue::client()?;
            loop {
                if let Err(e) = queue::cycle(&db, &http) {
                    eprintln!("{e}")
                }
                thread::sleep(Duration::from_secs(10))
            }
        }
        Some("--health") => {
            let db = queue::open()?;
            queue::load(&db)?;
            Ok(())
        }
        Some("--status") => {
            println!("{}", queue::status(&queue::open()?)?);
            Ok(())
        }
        #[cfg(windows)]
        Some("--windows-service") => windows::run(),
        Some("--service") => update::supervise(),
        Some("--trust-update-key") if args.len() == 4 => {
            println!("{}", update::trust_key(args[2].as_ref(), &args[3])?);
            Ok(())
        }
        Some("--update") if args.len() == 4 => update::stage(args[2].as_ref(), args[3].as_ref()),
        #[cfg(feature = "desktop")]
        Some("--panel") => desktop::run(),
        None => {
            #[cfg(feature = "desktop")]
            {
                if let Some(path) = update::updated_binary()? {
                    std::process::Command::new(path).arg("--panel").spawn()?;
                    return Ok(());
                }
                return desktop::run();
            }
            #[cfg(not(feature = "desktop"))]
            anyhow::bail!("Use --service para iniciar a sincronização")
        }
        _ => anyhow::bail!("Argumentos inválidos"),
    }
}
