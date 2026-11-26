use crate::{identity, instance, local_api, queue, update};
#[cfg(feature = "desktop")]
use crate::desktop;
#[cfg(windows)]
use crate::windows;
use anyhow::Result;

use std::{env, thread, time::Duration};
fn cli_admin(_db: &mut rusqlite::Connection, input: &serde_json::Value) -> Result<()> {
    identity::cli(input, false)
}
fn cli_authorize() -> Result<()> {
    let input = serde_json::from_reader(std::io::stdin().lock())?;
    cli_admin(&mut queue::open()?, &input)
}
#[cfg(windows)]
fn installer_bind() -> Result<()> {
    use std::io::Read;
    anyhow::ensure!(
        identity::installer_setup_available()?,
        "Esta instalação já está configurada. Acesse Configurações no aplicativo."
    );
    let input: serde_json::Value =
        serde_json::from_reader(std::io::stdin().lock().take(64 * 1024))?;
    let mut db = queue::open()?;
    anyhow::ensure!(
        queue::load(&db)?.is_none(),
        "Esta instalação já possui um estabelecimento vinculado."
    );
    let mut config: queue::Config = serde_json::from_value(input["config"].clone())?;
    anyhow::ensure!(
        config.est.len() == 14 && config.est.bytes().all(|digit| digit.is_ascii_digit()),
        "Informe o CNPJ do estabelecimento com 14 dígitos."
    );
    match input["action"].as_str() {
        Some("verify") => println!(
            "{}",
            serde_json::to_string(&queue::verify(&db, &mut config)?)?
        ),
        Some("commit") => queue::configure_installation(&mut db, config)?,
        _ => anyhow::bail!("Ação do instalador inválida."),
    }
    Ok(())
}

pub fn run() -> Result<()> {
    let args: Vec<String> = env::args().collect();
    match args.get(1).map(String::as_str) {
        Some("--create-admin") => {
            let user: serde_json::Value = serde_json::from_reader(std::io::stdin().lock())?;
            identity::cli(&user, true)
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
        #[cfg(windows)]
        Some("--installer-bind") => installer_bind(),
        Some("--pair") => {
            let input: serde_json::Value = serde_json::from_reader(std::io::stdin().lock())?;
            let mut db = queue::open()?;
            cli_admin(&mut db, &input)?;
            queue::configure(&mut db, serde_json::from_value(input["config"].clone())?)
        }
        Some("--worker") => worker(args.get(2).map(String::as_str)),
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

#[cfg(feature = "desktop")]
pub fn panel() -> Result<()> {
    desktop::run(true)
}

pub fn worker(owner: Option<&str>) -> Result<()> {
    let Some(_guard) = instance::acquire("worker")? else {
        std::process::exit(75)
    };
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
        let delay: u32 = db.query_row("SELECT interval FROM sync_options", [], |r| r.get(0))?;
        for _ in 0..delay {
            if instance::take("sync.request") || !instance::owner_matches(owner) {
                break;
            }
            thread::sleep(Duration::from_secs(1));
        }
    }
    Ok(())
}
