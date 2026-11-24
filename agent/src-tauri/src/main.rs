#![cfg_attr(all(windows, feature = "desktop"), windows_subsystem = "windows")]
mod access;
#[cfg(test)]
mod client_tests;
#[cfg(feature = "desktop")]
mod desktop;
mod documents;
mod instance;
mod local_api;
mod monitor;
#[cfg(feature = "desktop")]
mod native_service;
mod operations;
mod queue;
#[cfg(feature = "desktop")]
mod startup;
mod update;
#[cfg(windows)]
mod windows;
use anyhow::Result;
use std::{env, thread, time::Duration};
fn cli_admin(db: &mut rusqlite::Connection, input: &serde_json::Value) -> Result<()> {
    access::authenticate(
        db,
        input["login"].as_str().unwrap_or(""),
        input["password"].as_str().unwrap_or(""),
    )?;
    access::guard(true)?;
    Ok(())
}
fn cli_authorize() -> Result<()> {
    let input = serde_json::from_reader(std::io::stdin().lock())?;
    cli_admin(&mut queue::open()?, &input)
}
fn main() -> Result<()> {
    let args: Vec<String> = env::args().collect();
    match args.get(1).map(String::as_str) {
        Some("--create-admin") => {
            let user: serde_json::Value = serde_json::from_reader(std::io::stdin().lock())?;
            access::create(
                &mut queue::open()?,
                user["login"].as_str().unwrap_or(""),
                user["password"].as_str().unwrap_or(""),
                true,
                true,
            )
        }
        Some("--local-settings") | Some("--source") => {
            let input: serde_json::Value = serde_json::from_reader(std::io::stdin().lock())?;
            let mut db = queue::open()?;
            cli_admin(&mut db, &input)?;
            if args[1] == "--local-settings" {
                if let Some(options) = input.get("options") {
                    local_api::save(&db, serde_json::from_value(options.clone())?)?;
                }
                println!("{}", local_api::settings(&db)?);
            } else {
                let result = local_api::credential(
                    &db,
                    input["id"].as_i64(),
                    input["name"].as_str().unwrap_or(""),
                    input["channel"].as_str().unwrap_or(""),
                    input["action"].as_str().unwrap_or(""),
                )?;
                println!("{result}");
            }
            Ok(())
        }
        Some("--pair") => {
            let input: serde_json::Value = serde_json::from_reader(std::io::stdin().lock())?;
            let mut db = queue::open()?;
            cli_admin(&mut db, &input)?;
            queue::configure(&mut db, serde_json::from_value(input["config"].clone())?)
        }
        Some("--worker") => {
            let Some(_guard) = instance::acquire("worker")? else {
                std::process::exit(75)
            };
            let owner = args.get(2).map(String::as_str);
            let db = queue::open()?;
            let http = queue::client()?;
            local_api::start()?;
            while instance::owner_matches(owner) {
                db.execute(
                    "UPDATE runtime SET heartbeat=?,worker=?",
                    rusqlite::params![queue::now(), std::process::id()],
                )?;
                if let Err(e) = queue::cycle(&db, &http) {
                    eprintln!("{e}")
                }
                let delay: u32 =
                    db.query_row("SELECT interval FROM sync_options", [], |r| r.get(0))?;
                for _ in 0..delay {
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
            let db = queue::open()?;
            let s = queue::status(&db)?;
            println!(
                "{}",
                serde_json::json!({"panel":s["panel"],"worker_pid":s["worker_pid"],"heartbeat":s["heartbeat"],"counts":s["counts"],"version":s["version"]})
            );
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
            cli_authorize()?;
            println!("{}", update::trust_key(args[2].as_ref(), &args[3])?);
            Ok(())
        }
        Some("--update") if args.len() == 4 => {
            cli_authorize()?;
            update::stage(args[2].as_ref(), args[3].as_ref())
        }
        #[cfg(feature = "desktop")]
        Some("--panel") => desktop::run(false),
        None => {
            #[cfg(feature = "desktop")]
            {
                return desktop::run(true);
            }
            #[cfg(not(feature = "desktop"))]
            anyhow::bail!("Use --service para iniciar a sincronização")
        }
        _ => anyhow::bail!("Argumentos inválidos"),
    }
}
