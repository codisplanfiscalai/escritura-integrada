//! API, webhook e WebSocket fiscais usam o mesmo supervisor e a fila do monitor.
use crate::{access, instance, monitor, queue};
use anyhow::{ensure, Context, Result};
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
use std::{net::SocketAddr, sync::Arc, time::Duration};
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
    write_options(db, o)?;
    instance::signal("sync.request")
}
fn write_options(db: &Connection, o: Options) -> Result<()> {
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
    Ok(())
}
pub fn patch(db: &Connection, section: &str, values: &Value) -> Result<Value> {
    let mut current = settings(db)?;
    let keys: &[&str] = match section {
        "sources" => &["api", "webhook", "port"],
        "monitor" => &["interval", "extensions"],
        _ => anyhow::bail!("Grupo de parâmetros desconhecido"),
    };
    for key in keys {
        current[*key] = values.get(*key).context("Parâmetro ausente")?.clone();
    }
    write_options(db, serde_json::from_value(current)?)?;
    settings(db)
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
                matches!(channel, "api" | "webhook" | "websocket")
                    && !name.trim().is_empty()
                    && name.len() <= 80,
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
    Ok(db.query_row("SELECT s.id,s.channel FROM local_sources s,sync_options o WHERE s.digest=? AND s.channel=? AND s.active=1 AND ((s.channel IN ('api','websocket') AND o.api=1) OR (s.channel='webhook' AND o.webhook=1)) AND EXISTS(SELECT 1 FROM binding)",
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
async fn handle(request: Request<axum::body::Body>) -> Result<Reply> {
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
    if envelope {
        return enqueue_envelope(&hash, channel, &bytes);
    }
    enqueue(&hash, channel, &filename.unwrap_or_default(), &bytes)
}

#[derive(Deserialize)]
struct FileEnvelope {
    filename: String,
    content_base64: String,
}

fn enqueue_envelope(hash: &str, channel: &str, bytes: &[u8]) -> Result<Reply> {
    let Ok(envelope) = serde_json::from_slice::<FileEnvelope>(bytes) else {
        return Ok(fail(422, "Envelope JSON inválido"));
    };
    let Ok(raw) = STANDARD.decode(envelope.content_base64) else {
        return Ok(fail(422, "Conteúdo base64 inválido"));
    };
    enqueue(hash, channel, &envelope.filename, &raw)
}

fn enqueue(hash: &str, channel: &str, name: &str, raw: &[u8]) -> Result<Reply> {
    if raw.len() as u64 > queue::LIMIT {
        return Ok(fail(413, "Arquivo acima do limite"));
    }
    let mut db = queue::open()?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    let Some(label) = source(&tx, hash, channel)? else {
        return Ok(fail(401, "Origem revogada"));
    };
    let known: bool = tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM queue WHERE sha=?)",
        [format!("{:x}", Sha256::digest(raw))],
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
    let (sha, added) = match monitor::enqueue(&tx, name, &label, raw) {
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
pub(crate) fn receiver_id() -> Result<String> {
    let db = queue::open()?;
    db.execute("CREATE TABLE IF NOT EXISTS local_receiver(id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL)",[])?;
    let generated = uuid::Uuid::new_v4().to_string();
    db.execute(
        "INSERT OR IGNORE INTO local_receiver VALUES(1,?)",
        [generated],
    )?;
    Ok(
        db.query_row("SELECT value FROM local_receiver WHERE id=1", [], |row| {
            row.get(0)
        })?,
    )
}
async fn shares_listener(port: u16) -> bool {
    let Ok(expected) = receiver_id() else {
        return false;
    };
    let Ok(client) = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_millis(900))
        .build()
    else {
        return false;
    };
    let Ok(answer) = client
        .get(format!("http://127.0.0.1:{port}/health"))
        .send()
        .await
    else {
        return false;
    };
    if !answer.content_length().is_some_and(|n| n <= 4096) {
        return false;
    }
    answer
        .json::<Value>()
        .await
        .is_ok_and(|body| body["escritura_receiver"].as_str() == Some(&expected))
}
pub(crate) fn routes() -> axum::Router {
    use axum::routing::{get, post};
    async fn receive(req: axum::extract::Request) -> Reply {
        static LIMIT: std::sync::OnceLock<Arc<Semaphore>> = std::sync::OnceLock::new();
        let Ok(_slot) = LIMIT
            .get_or_init(|| Arc::new(Semaphore::new(8)))
            .clone()
            .try_acquire_owned()
        else {
            return fail(429, "Receptor ocupado");
        };
        match timeout(Duration::from_secs(45), handle(req)).await {
            Ok(Ok(v)) => v,
            Ok(Err(_)) => fail(503, "Armazenamento local indisponível"),
            Err(_) => fail(408, "Tempo de envio excedido"),
        }
    }
    axum::Router::new()
        .route("/v1/arquivos", post(receive))
        .route("/v1/arquivos/ws", get(fiscal_websocket))
        .route("/v1/recibos/:sha", get(receive))
        .route("/webhooks/arquivos", post(receive))
        .route("/webhooks/recibos/:sha", get(receive))
}
async fn fiscal_websocket(
    ws: axum::extract::ws::WebSocketUpgrade,
    axum::extract::ConnectInfo(peer): axum::extract::ConnectInfo<SocketAddr>,
    headers: axum::http::HeaderMap,
) -> axum::response::Response {
    use axum::response::IntoResponse;
    if !peer.ip().is_loopback() {
        return fail(403, "O receptor WebSocket fiscal aceita conexões locais.").into_response();
    }
    let token = headers
        .get("authorization")
        .and_then(|header| header.to_str().ok())
        .and_then(|header| header.strip_prefix("Bearer "))
        .filter(|value| !value.is_empty() && value.len() <= 128);
    let Some(token) = token else {
        return fail(401, "Token WebSocket inválido").into_response();
    };
    let hash = format!("{:x}", Sha256::digest(token.as_bytes()));
    let credential = hash.clone();
    let authorized =
        tokio::task::spawn_blocking(move || source(&queue::open()?, &credential, "websocket"))
            .await;
    match authorized {
        Ok(Ok(Some(_))) => (),
        Ok(Ok(None)) => return fail(401, "Token WebSocket inválido").into_response(),
        _ => return fail(503, "Receptor indisponível").into_response(),
    }
    static SOCKETS: std::sync::OnceLock<Arc<Semaphore>> = std::sync::OnceLock::new();
    let Ok(slot) = SOCKETS
        .get_or_init(|| Arc::new(Semaphore::new(8)))
        .clone()
        .try_acquire_owned()
    else {
        return fail(429, "Receptor ocupado").into_response();
    };
    let limit = (queue::LIMIT * 4 / 3 + 1024) as usize;
    ws.max_frame_size(limit)
        .max_message_size(limit)
        .on_upgrade(move |socket| async move {
            let _slot = slot;
            receive_fiscal_messages(socket, hash).await;
        })
}

async fn receive_fiscal_messages(mut socket: axum::extract::ws::WebSocket, hash: String) {
    use axum::extract::ws::Message;
    while let Ok(Some(Ok(message))) = timeout(Duration::from_secs(60), socket.recv()).await {
        let reply = match message {
            Message::Text(text) => {
                let credential = hash.clone();
                match tokio::task::spawn_blocking(move || {
                    enqueue_envelope(&credential, "websocket", text.as_bytes())
                })
                .await
                {
                    Ok(Ok(response)) => response,
                    _ => fail(503, "Armazenamento local indisponível"),
                }
            }
            Message::Close(_) => break,
            Message::Binary(_) => fail(422, "Envie um envelope JSON em mensagem de texto."),
            _ => continue,
        };
        let status = reply.status().as_u16();
        let bytes = reply.into_body().collect().await.unwrap().to_bytes();
        let result: Value = serde_json::from_slice(&bytes).unwrap_or_default();
        let text = json!({"status":status,"result":result}).to_string();
        if !matches!(
            timeout(Duration::from_secs(10), socket.send(Message::Text(text))).await,
            Ok(Ok(()))
        ) || status == 401
        {
            break;
        }
    }
}

async fn listen() -> Result<()> {
    let permits = Arc::new(Semaphore::new(8));
    let mut bound: Option<(u16, TcpListener, axum::Router)> = None;
    loop {
        let db = queue::open()?;
        let (port, enabled): (u16, bool) =
            db.query_row("SELECT port,(api OR webhook) FROM sync_options", [], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })?;
        if !enabled || bound.as_ref().is_some_and(|(old, _, _)| *old != port) {
            bound = None;
        }
        if enabled && bound.is_none() {
            match TcpListener::bind(("127.0.0.1", port)).await {
                Ok(listener) => {
                    let state = crate::app_state::SharedState::new();
                    state.init().map_err(anyhow::Error::msg)?;
                    let config = crate::runtime_config::resolve_internal_api_config(&state)
                        .map_err(anyhow::Error::msg)?;
                    let router = if port == config.port {
                        let api = crate::internal_api::server::build_api_state(&state, &config)
                            .map_err(anyhow::Error::msg)?;
                        crate::internal_api::routes::router(api)
                    } else {
                        routes()
                    };
                    bound = Some((port, listener, router));
                    db.execute("UPDATE sync_options SET listener='Em execução' WHERE listener<>'Em execução'",[])?;
                }
                Err(_) => {
                    let status = if shares_listener(port).await {
                        "Em execução na API interna"
                    } else {
                        "Porta ocupada ou indisponível"
                    };
                    db.execute(
                        "UPDATE sync_options SET listener=?1 WHERE listener<>?1",
                        [status],
                    )?;
                }
            }
        } else if !enabled {
            db.execute("UPDATE sync_options SET listener='' WHERE listener<>''", [])?;
        }
        drop(db);
        if let Some((_, listener, router)) = &bound {
            if let Ok(Ok((socket, peer))) = timeout(Duration::from_secs(1), listener.accept()).await
            {
                if let Ok(permit) = permits.clone().try_acquire_owned() {
                    let router = router.clone();
                    tokio::spawn(async move {
                        let _permit = permit;
                        let handler = service_fn(move |mut req: Request<Incoming>| {
                            use tower_service::Service;
                            req.extensions_mut()
                                .insert(axum::extract::ConnectInfo(peer));
                            router.clone().call(req.map(axum::body::Body::new))
                        });
                        let _ = timeout(
                            Duration::from_secs(45),
                            http1::Builder::new()
                                .keep_alive(false)
                                .serve_connection(TokioIo::new(socket), handler)
                                .with_upgrades(),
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
