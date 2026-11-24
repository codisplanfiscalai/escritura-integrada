//! Os dois pontos de entrada locais compartilham o supervisor e a fila do monitor.
use crate::{access, instance, monitor, queue};
use anyhow::{ensure, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use http_body_util::{BodyExt, Full};
use hyper::{
    body::{Bytes, Incoming},
    server::conn::http1,
    service::service_fn,
    Method, Request, Response,
};
use hyper_util::rt::TokioIo;
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{convert::Infallible, sync::Arc, time::Duration};
use tokio::{net::TcpListener, sync::Semaphore, time::timeout};

#[derive(Deserialize, Serialize)]
pub struct Options {
    pub api: bool,
    pub webhook: bool,
    pub port: u16,
    pub interval: u32,
    pub extensions: String,
}
pub fn settings(db: &Connection) -> Result<Value> {
    let mut out=db.query_row("SELECT api,webhook,port,interval,extensions,listener FROM sync_options",[],|r|Ok(json!({
        "api":r.get::<_,bool>(0)?,"webhook":r.get::<_,bool>(1)?,"port":r.get::<_,u16>(2)?,"interval":r.get::<_,u32>(3)?,
        "extensions":r.get::<_,String>(4)?,"listener":r.get::<_,String>(5)?})))?;
    let mut q = db.prepare("SELECT id,name,channel,active FROM local_sources ORDER BY id DESC")?;
    out["sources"]=json!(q.query_map([],|r|Ok(json!({"id":r.get::<_,i64>(0)?,"name":r.get::<_,String>(1)?,"channel":r.get::<_,String>(2)?,"active":r.get::<_,bool>(3)?})))?.collect::<rusqlite::Result<Vec<_>>>()?);
    Ok(out)
}
pub fn save(db: &Connection, o: Options) -> Result<()> {
    ensure!(
        o.port >= 1024 && (3..=3600).contains(&o.interval),
        "Informe porta de 1024 a 65535 e intervalo de 3 a 3600 segundos"
    );
    let ext = o.extensions.trim().to_ascii_lowercase();
    ensure!(
        ext == "*"
            || (!ext.is_empty()
                && ext.len() <= 200
                && ext.split(',').all(|x| !x.is_empty()
                    && x.len() <= 15
                    && x.bytes().all(|c| c.is_ascii_alphanumeric()))),
        "Separe as extensões por vírgulas ou use *"
    );
    db.execute(
        "UPDATE sync_options SET api=?,webhook=?,port=?,interval=?,extensions=?",
        params![o.api, o.webhook, o.port, o.interval, ext],
    )?;
    instance::signal("sync.request")
}
pub fn credential(
    db: &Connection,
    id: Option<i64>,
    name: &str,
    channel: &str,
    action: &str,
) -> Result<Value> {
    let token = access::token()?;
    let hash = format!("{:x}", Sha256::digest(token.as_bytes()));
    match (action, id) {
        ("create", None) => {
            ensure!(
                matches!(channel, "api" | "webhook") && !name.trim().is_empty() && name.len() <= 80,
                "Nome ou canal inválido"
            );
            db.execute(
                "INSERT INTO local_sources(name,channel,digest) VALUES(?,?,?)",
                params![name.trim(), channel, hash],
            )?;
        }
        ("rotate", Some(id)) => {
            ensure!(
                db.execute(
                    "UPDATE local_sources SET digest=? WHERE id=? AND active=1",
                    params![hash, id]
                )? == 1,
                "Origem indisponível"
            );
        }
        ("revoke", Some(id)) => {
            ensure!(
                db.execute("UPDATE local_sources SET active=0 WHERE id=?", [id])? == 1,
                "Origem indisponível"
            );
            return Ok(json!({}));
        }
        _ => anyhow::bail!("Ação indisponível"),
    }
    Ok(json!({"token":token}))
}
fn source(db: &Connection, hash: &str, channel: &str) -> Result<Option<String>> {
    Ok(db.query_row("SELECT s.id,s.channel FROM local_sources s,sync_options o WHERE s.digest=? AND s.channel=? AND s.active=1 AND ((s.channel='api' AND o.api=1) OR (s.channel='webhook' AND o.webhook=1)) AND EXISTS(SELECT 1 FROM binding)",
        params![hash,channel],|r|Ok(format!("{}:{}",r.get::<_,String>(1)?,r.get::<_,i64>(0)?))).optional()?)
}
type Reply = Response<Full<Bytes>>;
fn reply(code: u16, v: Value) -> Reply {
    Response::builder()
        .status(code)
        .header("Content-Type", "application/json")
        .header("Cache-Control", "no-store")
        .body(Full::new(Bytes::from(v.to_string())))
        .unwrap()
}
fn fail(code: u16, msg: &str) -> Reply {
    reply(code, json!({"error":msg}))
}
async fn handle(request: Request<Incoming>) -> Result<Reply> {
    let (parts, mut body) = request.into_parts();
    let path = parts.uri.path();
    let (channel, status) = match (&parts.method, path) {
        (&Method::POST, "/v1/arquivos") => ("api", None),
        (&Method::POST, "/webhooks/arquivos") => ("webhook", None),
        (&Method::GET, p) if p.starts_with("/v1/recibos/") => {
            ("api", p.strip_prefix("/v1/recibos/"))
        }
        (&Method::GET, p) if p.starts_with("/webhooks/recibos/") => {
            ("webhook", p.strip_prefix("/webhooks/recibos/"))
        }
        _ => return Ok(fail(404, "Rota indisponível")),
    };
    let value = parts
        .headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
        .or_else(|| {
            if channel == "webhook" {
                parts
                    .headers
                    .get("x-webhook-token")
                    .and_then(|v| v.to_str().ok())
            } else {
                None
            }
        })
        .unwrap_or("");
    if value.len() > 128 || value.is_empty() {
        return Ok(fail(401, "Token local inválido"));
    }
    let hash = format!("{:x}", Sha256::digest(value.as_bytes()));
    let auth = source(&queue::open()?, &hash, channel)?;
    let Some(label) = auth else {
        return Ok(fail(401, "Token local inválido"));
    };
    if let Some(id) = status {
        let db = queue::open()?;
        let row=db.query_row("SELECT q.receipt,q.error FROM queue q JOIN captures c USING(sha) WHERE q.sha=? AND c.source=?",params![id,label],|r|Ok(json!({"protocolo_local":id,"protocolo_escritura":r.get::<_,Option<String>>(0)?,"erro":r.get::<_,Option<String>>(1)?}))).optional()?;
        return Ok(row
            .map(|v| reply(200, v))
            .unwrap_or_else(|| fail(404, "Recibo indisponível")));
    }
    let filename = parts
        .headers
        .get("x-file-name")
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned)
        .or_else(|| {
            parts
                .uri
                .query()
                .and_then(|q| reqwest::Url::parse(&format!("http://localhost/?{q}")).ok())
                .and_then(|url| {
                    url.query_pairs()
                        .find(|(k, _)| k == "filename")
                        .map(|(_, v)| v.into_owned())
                })
        });
    let envelope = channel == "webhook"
        && filename.is_none()
        && parts
            .headers
            .get("content-type")
            .and_then(|v| v.to_str().ok())
            .is_some_and(|s| s.split(';').next() == Some("application/json"));
    let limit = if envelope {
        queue::LIMIT * 4 / 3 + 1024
    } else {
        queue::LIMIT
    } as usize;
    if parts
        .headers
        .get("content-length")
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.parse::<usize>().ok())
        .is_some_and(|n| n > limit)
    {
        return Ok(fail(413, "Arquivo acima do limite"));
    }
    let mut bytes = Vec::new();
    while let Some(frame) = body.frame().await {
        if let Ok(data) = frame?.into_data() {
            if bytes.len() + data.len() > limit {
                return Ok(fail(413, "Arquivo acima do limite"));
            }
            bytes.extend_from_slice(&data);
        }
    }
    let (name, raw) = if envelope {
        #[derive(Deserialize)]
        struct Envelope {
            filename: String,
            content_base64: String,
        }
        let Ok(e) = serde_json::from_slice::<Envelope>(&bytes) else {
            return Ok(fail(422, "Envelope JSON inválido"));
        };
        let Ok(raw) = STANDARD.decode(e.content_base64) else {
            return Ok(fail(422, "Conteúdo base64 inválido"));
        };
        (e.filename, raw)
    } else {
        (filename.unwrap_or_default(), bytes)
    };
    if raw.len() as u64 > queue::LIMIT {
        return Ok(fail(413, "Arquivo acima do limite"));
    }
    let mut db = queue::open()?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    if source(&tx, &hash, channel)?.is_none() {
        return Ok(fail(401, "Origem revogada"));
    }
    let known: bool = tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM queue WHERE sha=?)",
        [format!("{:x}", Sha256::digest(&raw))],
        |r| r.get(0),
    )?;
    let limit = 512_i64 * 1024 * 1024;
    if !known
        && tx.query_row(
            "SELECT COALESCE(SUM(length(raw)),0) FROM queue WHERE receipt IS NULL",
            [],
            |r| r.get::<_, i64>(0),
        )? + raw.len() as i64
            > limit
    {
        return Ok(fail(
            507,
            "Fila local cheia; tente novamente após sincronizar",
        ));
    }
    let (sha, added) = match monitor::enqueue(&tx, &name, &label, &raw) {
        Ok(v) => v,
        Err(e) if e.downcast_ref::<rusqlite::Error>().is_none() => {
            return Ok(fail(422, &e.to_string()))
        }
        Err(e) => return Err(e),
    };
    tx.commit()?;
    let _ = instance::signal("sync.request");
    Ok(reply(
        202,
        json!({"protocolo_local":sha,"sha256":sha,"duplicado":!added,"estado":"recebido_localmente"}),
    ))
}
async fn listen() -> Result<()> {
    let permits = Arc::new(Semaphore::new(8));
    let mut bound: Option<(u16, TcpListener)> = None;
    loop {
        let db = queue::open()?;
        let (port, enabled): (u16, bool) =
            db.query_row("SELECT port,(api OR webhook) FROM sync_options", [], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })?;
        if !enabled || bound.as_ref().is_some_and(|(old, _)| *old != port) {
            bound = None;
        }
        if enabled && bound.is_none() {
            match TcpListener::bind(("127.0.0.1", port)).await {
                Ok(listener) => {
                    bound = Some((port, listener));
                    db.execute("UPDATE sync_options SET listener='Em execução' WHERE listener<>'Em execução'",[])?;
                }
                Err(_) => {
                    db.execute("UPDATE sync_options SET listener='Porta ocupada ou indisponível' WHERE listener<>'Porta ocupada ou indisponível'",[])?;
                }
            }
        } else if !enabled {
            db.execute("UPDATE sync_options SET listener='' WHERE listener<>''", [])?;
        }
        drop(db);
        if let Some((_, listener)) = &bound {
            if let Ok(Ok((socket, _))) = timeout(Duration::from_secs(1), listener.accept()).await {
                if let Ok(permit) = permits.clone().try_acquire_owned() {
                    tokio::spawn(async move {
                        let _permit = permit;
                        let handler =
                            service_fn(|req| async {
                                Ok::<Reply, Infallible>(handle(req).await.unwrap_or_else(|_| {
                                    fail(503, "Armazenamento local indisponível")
                                }))
                            });
                        let _ = timeout(
                            Duration::from_secs(45),
                            http1::Builder::new()
                                .keep_alive(false)
                                .serve_connection(TokioIo::new(socket), handler),
                        )
                        .await;
                    });
                }
            }
        } else {
            tokio::time::sleep(Duration::from_secs(1)).await;
        }
    }
}
pub fn start() -> Result<()> {
    std::thread::Builder::new()
        .name("api-interna".into())
        .spawn(|| {
            if let Ok(rt) = tokio::runtime::Builder::new_multi_thread()
                .worker_threads(2)
                .enable_all()
                .build()
            {
                loop {
                    if rt.block_on(listen()).is_err() {
                        std::thread::sleep(Duration::from_secs(2));
                    }
                }
            }
        })?;
    Ok(())
}
