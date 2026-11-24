#![cfg_attr(all(windows, feature = "desktop"), windows_subsystem = "windows")]
#[cfg(feature = "desktop")]
mod desktop;
mod instance;
mod monitor;
mod operations;
mod queue;
mod startup;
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
            let Some(_guard) = instance::acquire("worker")? else {
                std::process::exit(75)
            };
            let owner = args.get(2).map(String::as_str);
            let db = queue::open()?;
            let http = queue::client()?;
            while instance::owner_matches(owner) {
                db.execute(
                    "UPDATE runtime SET heartbeat=?,worker=?",
                    rusqlite::params![queue::now(), std::process::id()],
                )?;
                if let Err(e) = queue::cycle(&db, &http) {
                    eprintln!("{e}")
                }
                for _ in 0..10 {
                    if instance::take("sync.request") || !instance::owner_matches(owner) {
                        break;
                    }
                    thread::sleep(Duration::from_secs(1));
                }
            }
            Ok(())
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
        Some("--service") | Some("--session-service") => {
            let session = args[1] == "--session-service";
            let Some(_guards) = instance::supervisor_guards(session)? else {
                return Ok(());
            };
            update::supervise(session)
        }
        Some("--hide-panel") => instance::signal("hide.request"),
        Some("--close-panel") => instance::signal("close.request"),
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
                    std::process::Command::new(path)
                        .arg("--panel")
                        .env("ESCRITURA_SYNC_LAUNCHER", std::env::current_exe()?)
                        .spawn()?;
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
