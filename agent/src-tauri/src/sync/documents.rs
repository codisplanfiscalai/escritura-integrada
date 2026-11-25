use crate::{access, queue::now};
use anyhow::{ensure, Result};
use quick_xml::{events::Event, Reader};
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Default, Debug, PartialEq, Eq, Serialize, Deserialize)]
struct Document {
    key: String,
    period: String,
    issuer: String,
    recipients: Vec<String>,
    cbs: Option<i64>,
    ibs: Option<i64>,
    model: String,
    number: String,
    event: bool,
    test: bool,
    authorized: bool,
}
fn cents(s: &str) -> Option<i64> {
    let (whole, fraction) = s.split_once('.').unwrap_or((s, ""));
    if whole.is_empty()
        || fraction.len() > 2
        || !whole
            .bytes()
            .chain(fraction.bytes())
            .all(|n| n.is_ascii_digit())
    {
        return None;
    }
    let mut num = whole.parse::<i64>().ok()?.checked_mul(100)?;
    if !fraction.is_empty() {
        num = num.checked_add(
            fraction.parse::<i64>().ok()? * (if fraction.len() == 1 { 10 } else { 1 }),
        )?;
    }
    Some(num)
}
pub(super) fn month(s: &str) -> bool {
    s.is_ascii()
        && s.len() == 7
        && s.as_bytes()[4] == b'-'
        && s[..4].bytes().all(|v| v.is_ascii_digit())
        && s[5..].bytes().all(|v| v.is_ascii_digit())
        && matches!(s.get(5..).and_then(|v| v.parse::<u8>().ok()), Some(1..=12))
}
fn parse(raw: &[u8]) -> Option<Document> {
    let mut d = Document::default();
    let mut tags: Vec<String> = Vec::new();
    let mut reader = Reader::from_reader(raw);
    let mut root = String::new();
    let mut status = String::new();
    let mut event = String::new();
    let mut env = String::new();
    let mut protocol_key = String::new();
    let mut ns = String::new();
    loop {
        match reader.read_event().ok()? {
            Event::Start(e) => {
                let tag = String::from_utf8(e.local_name().as_ref().to_vec()).ok()?;
                if tags.is_empty() {
                    if !root.is_empty() {
                        return None;
                    }
                    root = tag.clone();
                    for a in e.attributes().flatten() {
                        if a.key.as_ref() == b"xmlns"
                            || e.name()
                                .prefix()
                                .is_some_and(|p| a.key.as_ref() == [b"xmlns:", p.as_ref()].concat())
                        {
                            ns = String::from_utf8_lossy(&a.value).into_owned();
                        }
                    }
                }
                if tags.len() > 96 {
                    return None;
                }
                tags.push(tag.clone());
                if matches!(
                    tag.as_str(),
                    "infNFe" | "infCte" | "infCTe" | "infNF3e" | "infNFCom" | "infNFSe"
                ) && tags.len() <= 3
                {
                    for a in e.attributes().flatten() {
                        if a.key.as_ref() == b"Id" {
                            let id = String::from_utf8_lossy(&a.value);
                            d.key = id
                                .trim_start_matches(|c: char| c.is_ascii_alphabetic())
                                .to_owned();
                        }
                    }
                }
            }
            Event::End(_) => {
                tags.pop()?;
            }
            Event::Text(text) => {
                let value = text.decode().ok()?.trim().to_owned();
                if value.len() > 180 || tags.is_empty() {
                    continue;
                }
                let path = tags.join("/");
                if path.ends_with("/ide/dhEmi")
                    || path.ends_with("/ide/dEmi")
                    || path.ends_with("/infDPS/dCompet")
                {
                    d.period = value.get(..7).unwrap_or("").to_owned();
                } else if path.ends_with("/emit/CNPJ") || path.ends_with("/infDPS/prest/CNPJ") {
                    d.issuer = value;
                } else if [
                    "/dest/CNPJ",
                    "/toma4/CNPJ",
                    "/rem/CNPJ",
                    "/receb/CNPJ",
                    "/exped/CNPJ",
                    "/infDPS/toma/CNPJ",
                ]
                .iter()
                .any(|p| path.ends_with(p))
                {
                    d.recipients.push(value);
                } else if path.ends_with("/ide/mod") {
                    d.model = value;
                } else if [
                    "/ide/nNF",
                    "/ide/nCT",
                    "/ide/nNF3e",
                    "/ide/nNFCom",
                    "/infNFSe/nNFSe",
                ]
                .iter()
                .any(|p| path.ends_with(p))
                {
                    d.number = value;
                } else if path.ends_with("/total/IBSCBSTot/gCBS/vCBS")
                    || path.ends_with("/IBSCBS/totCIBS/gCBS/vCBS")
                {
                    d.cbs = cents(&value);
                } else if path.ends_with("/total/IBSCBSTot/gIBS/vIBS")
                    || path.ends_with("/IBSCBS/totCIBS/gIBS/vIBSTot")
                {
                    d.ibs = cents(&value);
                } else if path.ends_with("/infProt/cStat")
                    || path.ends_with("/retEvento/infEvento/cStat")
                    || path.ends_with("/infNFSe/cStat")
                {
                    status = value;
                } else if path.ends_with("/retEvento/infEvento/tpEvento") {
                    event = value;
                } else if path.ends_with("/retEvento/infEvento/chNFe")
                    || path.ends_with("/retEvento/infEvento/chCTe")
                {
                    d.key = value;
                } else if path.contains("/infProt/") && tags.last()?.starts_with("ch") {
                    protocol_key = value;
                } else if tags.last()? == "tpAmb" {
                    if !env.is_empty() && env != value {
                        return None;
                    }
                    env = value;
                }
            }
            Event::DocType(_) => return None,
            Event::Eof => break,
            _ => {}
        }
    }
    if !tags.is_empty() || d.key.is_empty() {
        return None;
    }
    let expected = match root.as_str() {
        "nfeProc" | "procEventoNFe" => "http://www.portalfiscal.inf.br/nfe",
        "cteProc" | "procEventoCTe" => "http://www.portalfiscal.inf.br/cte",
        "nf3eProc" => "http://www.portalfiscal.inf.br/nf3e",
        "nfcomProc" => "http://www.portalfiscal.inf.br/nfcom",
        "NFSe" => "http://www.sped.fazenda.gov.br/nfse",
        _ => return None,
    };
    if expected != ns || !matches!(env.as_str(), "1" | "2") {
        return None;
    }
    d.test = env == "2";
    d.event = root.starts_with("procEvento");
    if d.event {
        d.authorized = matches!(event.as_str(), "110111" | "110112") && status == "135";
    } else if root == "NFSe" {
        d.model = "NFS-e".into();
        d.authorized = matches!(status.as_str(), "100" | "150");
    } else {
        d.authorized = matches!(status.as_str(), "100" | "150") && protocol_key == d.key;
    }
    if !d.event && !month(&d.period) {
        return None;
    }
    Some(d)
}
fn owned_xml(raw: &[u8], est: &str) -> Option<Document> {
    let mut reader = Reader::from_reader(raw);
    let mut tags = Vec::<String>::new();
    let mut doc = Document::default();
    let mut own = false;
    let mut closed = false;
    loop {
        match reader.read_event().ok()? {
            Event::Start(e) => {
                if closed || tags.len() >= 96 {
                    return None;
                }
                let t = String::from_utf8(e.local_name().as_ref().to_vec()).ok()?;
                if tags.is_empty() {
                    doc.model = t.clone();
                }
                tags.push(t);
            }
            Event::End(_) => {
                tags.pop()?;
                if tags.is_empty() {
                    closed = true;
                }
            }
            Event::Text(t) if tags.len() >= 2 && tags.last()?.eq_ignore_ascii_case("CNPJ") => {
                let parent = &tags[tags.len() - 2];
                if matches!(
                    parent.as_str(),
                    "emit" | "dest" | "toma" | "prest" | "rem" | "receb" | "exped" | "toma4"
                ) && t.decode().ok()?.trim() == est
                {
                    own = true;
                    if parent == "emit" || parent == "prest" {
                        doc.issuer = est.to_owned();
                    } else {
                        doc.recipients.push(est.to_owned());
                    }
                }
            }
            Event::DocType(_) => return None,
            Event::Eof => break,
            _ => {}
        }
    }
    if own && closed && tags.is_empty() {
        Some(doc)
    } else {
        None
    }
}
pub(crate) fn readable_xml(db: &Connection, raw: &[u8], est: &str) -> Result<bool> {
    let Some(doc) = parse(raw).or_else(|| owned_xml(raw, est)) else {
        return Ok(false);
    };
    if doc.event {
        return Ok(doc.key.get(6..20) == Some(est)
            || db.query_row(
                "SELECT EXISTS(SELECT 1 FROM local_numbers WHERE doc=? AND event=0)",
                [doc.key],
                |row| row.get::<_, bool>(0),
            )?);
    }
    Ok(doc.issuer == est || doc.recipients.iter().any(|id| id == est))
}

pub(super) fn fiscal_period(raw: &[u8]) -> Option<String> {
    let document = parse(raw)?;
    (!document.event && month(&document.period)).then_some(document.period)
}
pub fn archive(db: &Connection, sha: &str, raw: &[u8]) -> Result<()> {
    let est: String = db.query_row("SELECT est FROM binding WHERE id=1", [], |r| r.get(0))?;
    if let Some(d) = parse(raw).or_else(|| owned_xml(raw, &est)) {
        if d.key.is_empty() || d.event || d.issuer == est || d.recipients.contains(&est) {
            db.execute(
                "INSERT OR IGNORE INTO document_archive(sha,raw) VALUES(?,?)",
                params![sha, raw],
            )?;
            db.execute(
                "INSERT OR IGNORE INTO local_numbers VALUES(?,?,?,?,?)",
                params![sha, d.key, d.period, d.event, serde_json::to_string(&d)?],
            )?;
        }
    }
    Ok(())
}
fn authorized(db: &Connection) -> Result<()> {
    crate::identity::guard("sync:view")?;
    ensure!(access::analytics(db)?,"Apuração local indisponível. Confira a liberação da empresa e a última conexão com o Escritura.");
    Ok(())
}
pub fn summary(db: &Connection, period: &str) -> Result<Value> {
    authorized(db)?;
    ensure!(
        period.is_ascii() && month(period),
        "Informe a competência no formato AAAA-MM"
    );
    let est: String = db.query_row("SELECT est FROM binding", [], |r| r.get(0))?;
    let mut q=db.prepare("SELECT n.sha,n.details FROM local_numbers n WHERE n.period=? OR (n.event=1 AND EXISTS(SELECT 1 FROM local_numbers d WHERE d.doc=n.doc AND d.period=?)) ORDER BY n.doc,n.sha")?;
    let mut docs: BTreeMap<String, (String, Document, bool)> = BTreeMap::new();
    let mut cancellations = BTreeSet::new();
    for row in q.query_map([period, period], |r| {
        Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
    })? {
        let (sha, details) = row?;
        let d: Document = serde_json::from_str(&details)?;
        if d.event {
            if d.authorized && !d.test {
                cancellations.insert(d.key);
            }
            continue;
        }
        if d.test {
            continue;
        }
        if let Some((_, other, conflict)) = docs.get_mut(&d.key) {
            *conflict |= other != &d;
        } else {
            docs.insert(d.key.clone(), (sha, d, false));
        }
    }
    let mut rows = Vec::new();
    let mut totals = [[0i128; 2]; 2];
    let mut known = [[0u32; 2]; 2];
    let mut counts = [0u32; 2];
    let mut excluded = 0;
    let mut unresolved = false;
    for (key, (sha, d, conflict)) in docs {
        let incoming = d.issuer != est;
        let idx = incoming as usize;
        let reason = if cancellations.contains(&key) {
            "Cancelado"
        } else if conflict {
            "Versões divergentes"
        } else if !d.authorized {
            "Protocolo inconclusivo"
        } else {
            ""
        };
        if reason.is_empty() {
            counts[idx] += 1;
            for (t, v) in [d.cbs, d.ibs].iter().enumerate() {
                if let Some(v) = v {
                    totals[idx][t] += i128::from(*v);
                    known[idx][t] += 1;
                }
            }
        } else {
            excluded += 1;
            unresolved |= reason != "Cancelado";
        }
        rows.push(json!({"key":key,"sha":sha,"model":d.model,"number":d.number,"direction":if incoming{"Entrada"}else{"Saída"},"cbs":d.cbs.map(|v|v.to_string()),"ibs":d.ibs.map(|v|v.to_string()),"reason":reason}));
    }
    let metrics=(0..2).map(|i|json!({"direction":if i==0{"Saídas"}else{"Entradas"},"count":counts[i],"cbs":(known[i][0]>0).then(||totals[i][0].to_string()),"ibs":(known[i][1]>0).then(||totals[i][1].to_string()),"missing_cbs":counts[i]-known[i][0],"missing_ibs":counts[i]-known[i][1]})).collect::<Vec<_>>();
    let difference = |t: usize| {
        (!unresolved
            && counts.iter().sum::<u32>() > 0
            && known[0][t] == counts[0]
            && known[1][t] == counts[1])
            .then(|| (totals[0][t] - totals[1][t]).to_string())
    };
    Ok(
        json!({"rows":rows,"metrics":metrics,"difference":{"cbs":difference(0),"ibs":difference(1)},"excluded":excluded,"period":period,"establishment":est}),
    )
}
pub fn preview(db: &Connection, sha: &str) -> Result<Value> {
    authorized(db)?;
    let (raw,details):(Vec<u8>,String)=db.query_row("SELECT a.raw,n.details FROM document_archive a JOIN local_numbers n USING(sha) WHERE a.sha=? AND (n.event=0 OR EXISTS(SELECT 1 FROM local_numbers orig WHERE orig.doc=n.doc AND orig.event=0) OR substr(n.doc,7,14)=(SELECT est FROM binding))",[sha],|r|Ok((r.get(0)?,r.get(1)?)))?;
    let d: Document = serde_json::from_str(&details)?;
    Ok(json!({"document":d,"xml":String::from_utf8_lossy(&raw)}))
}
pub fn report(db: &Connection, period: &str) -> Result<Value> {
    crate::identity::guard("sync:view")?;
    ensure!(period.is_ascii() && month(period), "Competência inválida");
    let mut q=db.prepare("SELECT CASE WHEN m.path LIKE 'api:%' THEN 'API local' WHEN m.path LIKE 'webhook:%' THEN 'Webhook' ELSE 'Pasta' END AS source,COALESCE(p.state,CASE WHEN q.receipt IS NOT NULL THEN 'recebido' WHEN q.error IS NOT NULL THEN 'nova tentativa' ELSE 'na fila' END),count(*),sum(m.size),max(q.delivered) FROM metadata m JOIN queue q USING(sha) LEFT JOIN processing p USING(sha) WHERE strftime('%Y-%m',m.noticed,'unixepoch','localtime')=? GROUP BY 1,2 ORDER BY 1,2")?;
    let rows=q.query_map([period],|r|Ok(json!({"source":r.get::<_,String>(0)?,"status":r.get::<_,String>(1)?,"files":r.get::<_,i64>(2)?,"bytes":r.get::<_,i64>(3)?,"last":r.get::<_,Option<i64>>(4)?})))?.collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(json!({"rows":rows,"at":now()}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_values() {
        assert_eq!(cents("120.03"), Some(12003));
        assert_eq!(cents("0.7"), Some(70));
        assert_eq!(cents("1.005"), None);
        assert!(!month("2026-15"));
    }
}
