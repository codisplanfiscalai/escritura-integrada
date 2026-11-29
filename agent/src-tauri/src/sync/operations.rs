use crate::{
    instance,
    queue::{self, now},
};
use anyhow::{ensure, Result};
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use std::path::PathBuf;

pub fn folders(db: &mut Connection, dirs: Vec<PathBuf>, recursive: bool) -> Result<()> {
    let prior = queue::load(db)?.ok_or_else(|| anyhow::anyhow!("Conclua o pareamento primeiro"))?;

    let mut cleaned = Vec::new();
    for p in dirs {
        let p = if prior.dirs.contains(&p) {
            p
        } else {
            queue::validate_dirs(&[p])?.remove(0)
        };
        if !cleaned.contains(&p) {
            cleaned.push(p)
        }
    }
    let tx = db.transaction()?;
    tx.execute(
        "UPDATE binding SET dirs=? WHERE id=1",
        [serde_json::to_string(&cleaned)?],
    )?;
    tx.execute("UPDATE runtime SET recursive=?", [recursive])?;
    tx.commit()?;
    instance::signal("sync.request")
}
pub fn control(db: &Connection, action: &str, sha: Option<&str>) -> Result<()> {
    match action {
        "pause" => {
            db.execute("UPDATE runtime SET paused=1", [])?;
        }
        "resume" => {
            db.execute("UPDATE runtime SET paused=0", [])?;
        }
        "scan" => {}
        "retry" => {
            let sha = sha.unwrap_or("");
            let tx = db.unchecked_transaction()?;
            let rows = tx.execute(
                "UPDATE queue SET next=0 WHERE sha=? AND receipt IS NULL",
                [sha],
            )?;
            ensure!(rows == 1, "Este arquivo não está pendente");
            tx.execute("DELETE FROM file_holds WHERE sha=?", [sha])?;
            tx.commit()?;
        }
        "receipt" => {
            let sha = sha.unwrap_or("");
            let rows=db.execute("INSERT INTO processing(sha,state,detail,due) SELECT sha,'aguardando','',1 FROM queue WHERE sha=? AND receipt IS NOT NULL ON CONFLICT(sha) DO UPDATE SET due=1",[sha])?;
            ensure!(rows == 1, "Sem recibo para consultar");
        }
        _ => anyhow::bail!("Comando desconhecido"),
    };
    instance::signal("sync.request")
}
const FROM:&str=" FROM queue q LEFT JOIN metadata m ON m.sha=q.sha LEFT JOIN file_holds h ON h.sha=q.sha LEFT JOIN processing p ON p.sha=q.sha ";
const PERIOD: &str = "(?3='' OR EXISTS(SELECT 1 FROM file_competence f WHERE f.sha=q.sha AND f.period=?3) OR EXISTS(SELECT 1 FROM local_numbers n WHERE n.sha=q.sha AND n.period=?3))";
const STATE: &str = "CASE
    WHEN p.state='parcial' THEN 'partial'
    WHEN p.state='revisao' OR h.sha IS NOT NULL THEN 'review'
    WHEN p.state IN ('disponivel','evento','concluido') THEN 'valid'
    ELSE 'pending' END";

fn check_period(period: &str) -> Result<()> {
    ensure!(
        period.is_empty() || crate::documents::month(period),
        "Competência inválida"
    );
    Ok(())
}

pub fn fiscal_overview(db: &Connection, period: &str) -> Result<Value> {
    check_period(period)?;
    let mut counts = json!({"valid":0,"review":0,"partial":0,"pending":0});
    let sql = format!("SELECT {STATE},count(*) {FROM} WHERE {PERIOD} GROUP BY 1");
    let mut query = db.prepare(&sql)?;
    for row in query.query_map(params!["", 0, period], |r| {
        Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
    })? {
        let (state, count) = row?;
        counts[state] = json!(count);
    }
    let recent = file_rows(db, &format!("{FROM} WHERE {PERIOD}"), "", 0, period, 5)?;
    Ok(json!({"counts":counts,"recent":recent}))
}

pub fn files(db: &Connection, filter: &str, term: &str, page: u32, period: &str) -> Result<Value> {
    ensure!(term.chars().count() <= 160, "Busca muito longa");
    check_period(period)?;
    let classified;
    let state = match filter {
        "all" => "1=1",
        "pending" => "q.receipt IS NULL AND q.error IS NULL AND h.sha IS NULL",
        "error" => "q.receipt IS NULL AND (q.error IS NOT NULL OR h.sha IS NOT NULL)",
        "delivered" => "q.receipt IS NOT NULL",
        "review" => "p.state IN ('revisao','parcial','aguardando_xml')",
        "valid" | "invalid" | "partial" | "awaiting" => {
            let outcome = match filter {
                "invalid" => "review",
                "awaiting" => "pending",
                _ => filter,
            };
            classified = format!("({STATE})='{outcome}'");
            &classified
        }
        _ => anyhow::bail!("Filtro inválido"),
    };
    let where_sql=format!("{FROM} WHERE ({state}) AND {PERIOD} AND (?1='' OR instr(lower(q.name),lower(?1))>0 OR instr(q.sha,?1)>0 OR instr(q.receipt,?1)>0 OR instr(m.doc,?1)>0)");
    let total: i64 = db.query_row(
        &format!("SELECT count(*) {where_sql}"),
        params![term, 0, period],
        |r| r.get(0),
    )?;
    let page = page.min(total.saturating_sub(1).max(0) as u32 / 50);
    let records = file_rows(db, &where_sql, term, page * 50, period, 50)?;
    Ok(json!({"files":records,"total":total,"page":page}))
}

fn file_rows(
    db: &Connection,
    where_sql: &str,
    term: &str,
    offset: u32,
    period: &str,
    limit: u32,
) -> Result<Vec<Value>> {
    let sql=format!("SELECT q.sha,q.name,q.receipt,q.error,q.tries,q.next,q.delivered,m.kind,m.doc,m.path,m.size,m.noticed,h.reason,p.state,p.detail,COALESCE((SELECT group_concat(period, ', ' ORDER BY period) FROM file_competence WHERE sha=q.sha),(SELECT n.period FROM local_numbers n WHERE n.sha=q.sha AND n.period<>'')),(SELECT json_group_array(source) FROM (SELECT source FROM captures WHERE sha=q.sha ORDER BY source LIMIT 20)) {where_sql} ORDER BY q.rowid DESC LIMIT ?4 OFFSET ?2");
    let mut stmt = db.prepare(&sql)?;
    let records=stmt.query_map(params![term,offset,period,limit],|r|Ok(json!({"id":r.get::<_,String>(0)?,"name":r.get::<_,String>(1)?,"receipt":r.get::<_,Option<String>>(2)?,"error":r.get::<_,Option<String>>(3)?,"tries":r.get::<_,i64>(4)?,"next":r.get::<_,i64>(5)?,"delivered":r.get::<_,Option<i64>>(6)?,"kind":r.get::<_,Option<String>>(7)?,"doc":r.get::<_,Option<String>>(8)?,"path":r.get::<_,Option<String>>(9)?,"size":r.get::<_,Option<i64>>(10)?,"noticed":r.get::<_,Option<i64>>(11)?,"hold":r.get::<_,Option<String>>(12)?,"processing":r.get::<_,Option<String>>(13)?,"detail":r.get::<_,Option<String>>(14)?,"competence":r.get::<_,Option<String>>(15)?,"origins":serde_json::from_str::<Vec<String>>(&r.get::<_,String>(16)?).unwrap_or_default()})))?.collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(records)
}
pub fn status(db: &Connection) -> Result<Value> {
    let config = queue::load(db)?.map(|mut c| {
        c.token.clear();
        c
    });
    let mut out=db.query_row("SELECT paused,recursive,heartbeat,worker,scanned,contact,net,net_until FROM runtime WHERE id=1",[],|r|{
        let beat:i64=r.get(2)?; Ok(json!({"paused":r.get::<_,bool>(0)?,"recursive":r.get::<_,bool>(1)?,"heartbeat":beat,"worker_pid":r.get::<_,i64>(3)?,"worker_running":beat>now()-90,"scanned":r.get::<_,i64>(4)?,"contact":r.get::<_,i64>(5)?,"net":r.get::<_,String>(6)?,"net_until":r.get::<_,i64>(7)?}))})?;
    let counts=db.query_row("SELECT count(*),count(receipt),count(*) FILTER(WHERE receipt IS NULL AND (error IS NOT NULL OR EXISTS(SELECT 1 FROM file_holds h WHERE h.sha=q.sha))),max(delivered) FROM queue q",[],|r|{let all:i64=r.get(0)?;let done:i64=r.get(1)?;let errors:i64=r.get(2)?;Ok(json!({"total":all,"delivered":done,"error":errors,"pending":all-done-errors,"last_delivery":r.get::<_,Option<i64>>(3)?}))})?;
    let panel=db.query_row("SELECT pid,visible,activations,EXISTS(SELECT 1 FROM frontend WHERE frontend.pid=panel.pid) FROM panel WHERE id=1",[],|r|Ok(json!({"pid":r.get::<_,i64>(0)?,"visible":r.get::<_,bool>(1)?,"activations":r.get::<_,i64>(2)?,"ui_ready":r.get::<_,bool>(3)?}))).optional()?;
    let mut stmt = db.prepare("SELECT checked,count,added,detail FROM folders WHERE path=?")?;
    let mut folders = Vec::new();
    if let Some(c) = &config {
        for dir in &c.dirs {
            let path = dir.to_string_lossy();
            let result=stmt.query_row([&*path],|r|Ok(json!({"path":path,"checked":r.get::<_,i64>(0)?,"count":r.get::<_,i64>(1)?,"added":r.get::<_,i64>(2)?,"detail":r.get::<_,String>(3)?}))).optional()?;
            folders.push(result.unwrap_or_else(
                || json!({"path":path,"checked":0,"count":0,"added":0,"detail":""}),
            ));
        }
    }
    let last=db.query_row("SELECT name,receipt FROM queue WHERE receipt IS NOT NULL ORDER BY delivered DESC,rowid DESC LIMIT 1",[],|r|Ok(json!({"name":r.get::<_,String>(0)?,"receipt":r.get::<_,String>(1)?}))).optional()?;
    let reviews: i64 = db.query_row(
        "SELECT count(*) FROM processing WHERE state IN ('parcial','revisao','aguardando_xml')",
        [],
        |r| r.get(0),
    )?;
    let mut daily=db.prepare("SELECT date(delivered,'unixepoch','localtime'),count(*) FROM queue WHERE delivered>=strftime('%s','now','localtime','start of day','-6 days','utc') GROUP BY 1 ORDER BY 1")?;
    out["daily"] = json!(daily
        .query_map([], |r| Ok(
            json!({"day":r.get::<_,String>(0)?,"count":r.get::<_,i64>(1)?})
        ))?
        .collect::<rusqlite::Result<Vec<_>>>()?);
    let mut sources = db.prepare(
        "WITH observed_sources AS (
            SELECT DISTINCT sha, CASE
                WHEN source LIKE 'api:%' THEN 'API local'
                WHEN source LIKE 'webhook:%' THEN 'Webhook local'
                WHEN source LIKE 'websocket:%' THEN 'WebSocket fiscal'
                ELSE 'Pastas monitoradas' END AS channel, received
            FROM captures
        ), files_by_channel AS (
            SELECT sha, channel, max(received) AS received FROM observed_sources GROUP BY sha,channel
        )
        SELECT channel,count(*),count(receipt),
               count(*) FILTER(WHERE receipt IS NULL AND error IS NULL),
               count(*) FILTER(WHERE receipt IS NULL AND error IS NOT NULL),max(received)
        FROM files_by_channel JOIN queue USING(sha) GROUP BY channel ORDER BY channel",
    )?;
    out["origins"] = json!(sources
        .query_map([], |r| {
            Ok(json!({
                "origin": r.get::<_, String>(0)?,
                "captured": r.get::<_, i64>(1)?,
                "delivered": r.get::<_, i64>(2)?,
                "pending": r.get::<_, i64>(3)?,
                "errors": r.get::<_, i64>(4)?,
                "last_capture": r.get::<_, Option<i64>>(5)?
            }))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?);
    out["last"] = json!(last);
    out["panel"] = json!(panel);
    out["folders"] = json!(folders);
    out["config"] = json!(config);
    out["local_analytics"] = queue::load(db)?
        .is_some()
        .then(|| crate::access::analytics(db))
        .transpose()?
        .unwrap_or(false)
        .into();
    out["company_name"] = db
        .query_row("SELECT company_name FROM sync_options", [], |r| {
            r.get::<_, String>(0)
        })?
        .into();
    out["counts"] = counts;
    out["reviews"] = reviews.into();
    out["version"] = env!("CARGO_PKG_VERSION").into();
    // Mantém a listagem do --status da versão 0.1 e usa paginação independente no painel.
    out["files"] = files(db, "all", "", 0, "")?["files"].take();
    out["error"] = json!(folders
        .iter()
        .filter_map(|f| f["detail"].as_str())
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join("\n"));
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn origin_summary_counts_a_file_once_per_channel() -> Result<()> {
        let db = queue::initialize(Connection::open_in_memory()?)?;
        db.execute_batch(
            "INSERT INTO queue(sha,name,receipt,error) VALUES
             ('a','A.xml','protocol-a',NULL),('b','B.xml',NULL,'timeout');
             INSERT INTO captures(sha,source,received) VALUES
             ('a','api:1',10),('a','api:2',20),('a','webhook:3',15),('b','api:1',30);",
        )?;
        let summary = status(&db)?;
        assert_eq!(
            summary["origins"][0],
            json!({"origin":"API local","captured":2,"delivered":1,
                   "pending":0,"errors":1,"last_capture":30})
        );
        let files = files(&db, "delivered", "", 0, "")?;
        assert_eq!(
            files["files"][0]["origins"],
            json!(["api:1", "api:2", "webhook:3"])
        );
        Ok(())
    }

    #[test]
    fn fiscal_dashboard_matches_queue_filters_for_each_competence() -> Result<()> {
        let db = queue::initialize(Connection::open_in_memory()?)?;
        db.execute_batch(
            "
            INSERT INTO queue(sha,name,receipt) VALUES
              ('validated','válido.xml','protocolo-1'), ('review','revisar.xml','protocolo-2'),
              ('partial','lote.zip','protocolo-3'), ('waiting','recebido.xml','protocolo-4'),
              ('unknown','sem-data.xml',NULL);
            INSERT INTO processing(sha,state,detail,due) VALUES
              ('validated','disponivel','',0), ('review','revisao','',0),
              ('partial','parcial','',0), ('waiting','recebido','',0);
            INSERT INTO file_competence(sha,period) VALUES
              ('validated','2026-11'), ('review','2026-10'), ('partial','2026-11'),
              ('partial','2026-10'), ('waiting','2026-11');
        ",
        )?;
        assert_eq!(
            fiscal_overview(&db, "2026-11")?["counts"],
            json!({"valid":1,"review":0,"partial":1,"pending":1})
        );
        assert_eq!(
            fiscal_overview(&db, "2026-10")?["counts"],
            json!({"valid":0,"review":1,"partial":1,"pending":0})
        );
        assert_eq!(fiscal_overview(&db, "")?["counts"]["pending"], 2);
        assert_eq!(
            files(&db, "partial", "", 0, "2026-10")?["files"][0]["competence"],
            "2026-10, 2026-11"
        );
        assert_eq!(files(&db, "invalid", "", 0, "2026-11")?["total"], 0);
        assert_eq!(
            files(&db, "awaiting", "", 0, "2026-11")?["files"][0]["id"],
            "waiting"
        );
        Ok(())
    }
}
