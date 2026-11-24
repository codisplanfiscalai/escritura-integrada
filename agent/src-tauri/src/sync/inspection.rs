//! Leitura para conferência. A prévia não enfileira, grava ou transmite o conteúdo.
use crate::{access, documents, monitor, queue};
use anyhow::{ensure, Context, Result};
use quick_xml::{events::Event, Reader};
use rusqlite::{Connection, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    io::{Cursor, Read},
};
use zip::ZipArchive;

fn xml_structure(raw: &[u8]) -> Result<Value> {
    let mut reader = Reader::from_reader(raw);
    let mut depth = 0usize;
    let mut root = None;
    let mut groups = BTreeMap::<String, usize>::new();
    let mut nodes = 0;
    loop {
        let event = reader.read_event().context("XML malformado")?;
        let start = matches!(event, Event::Start(_));
        match event {
            Event::Start(e) | Event::Empty(e) => {
                nodes += 1;
                ensure!(
                    nodes <= 200_000 && depth < 100,
                    "Estrutura XML excede os limites de leitura"
                );
                let name = String::from_utf8(e.local_name().as_ref().to_vec())?;
                if depth == 0 {
                    ensure!(root.is_none(), "XML possui mais de uma raiz");
                    let mut ns = String::new();
                    let mut version = String::new();
                    let prefix = e.name().prefix().map(|p| p.as_ref().to_vec());
                    for attr in e.attributes() {
                        let attr = attr.context("Atributo XML inválido")?;
                        if attr.key.as_ref() == b"versao" {
                            version = attr.unescape_value()?.into_owned();
                        }
                        let attr_name = attr.key.as_ref();
                        if (prefix.is_none() && attr_name == b"xmlns")
                            || prefix
                                .as_deref()
                                .is_some_and(|p| attr_name.strip_prefix(b"xmlns:") == Some(p))
                        {
                            ns = attr.unescape_value()?.into_owned();
                        }
                    }
                    root = Some(json!({"root":name,"namespace":ns,"version":version}));
                } else if depth == 1 {
                    *groups.entry(name).or_default() += 1;
                }
                depth += usize::from(start);
            }
            Event::End(_) => depth = depth.checked_sub(1).context("Fechamento XML inesperado")?,
            Event::DocType(_) => anyhow::bail!("XML com DTD requer revisão"),
            Event::Text(e) if depth == 0 => {
                ensure!(e.as_ref().trim_ascii().is_empty(), "Texto fora da raiz XML")
            }
            Event::CData(_) if depth == 0 => anyhow::bail!("Texto fora da raiz XML"),
            Event::Eof => break,
            _ => {}
        }
    }
    ensure!(depth == 0, "XML incompleto");
    let mut result = root.context("XML sem elemento raiz")?;
    result["groups"] = json!(groups);
    result["elements"] = json!(nodes);
    Ok(result)
}

fn inspect_content(
    db: &Connection,
    est: &str,
    name: &str,
    raw: &[u8],
    member: Option<usize>,
) -> Result<Value> {
    let sha = format!("{:x}", Sha256::digest(raw));
    let (kind, _) = monitor::classify(raw);
    let start = raw
        .strip_prefix(&[0xef, 0xbb, 0xbf])
        .unwrap_or(raw)
        .trim_ascii_start();
    let mut result = json!({"name":name,"sha":sha,"size":raw.len(),"kind":kind});
    if kind == "ZIP" {
        let mut archive = ZipArchive::new(Cursor::new(raw)).context("Estrutura ZIP inválida")?;
        ensure!(
            archive.len() <= 1000,
            "Quantidade de membros acima do limite do pacote"
        );
        if let Some(index) = member {
            let entry = archive.by_index(index).context("Membro ZIP indisponível")?;
            ensure!(
                entry.is_file()
                    && entry.enclosed_name().is_some()
                    && !entry.is_symlink()
                    && !entry.encrypted(),
                "Membro ZIP protegido ou caminho inválido"
            );
            let limit = queue::LIMIT;
            ensure!(
                entry.size() <= limit
                    && entry.size() <= entry.compressed_size().max(1).saturating_mul(200),
                "Tamanho ou expansão do membro acima do limite da prévia"
            );
            let name = entry.name().to_owned();
            let mut body = Vec::new();
            entry
                .take(limit + 1)
                .read_to_end(&mut body)
                .context("Falha ao ler o membro ZIP")?;
            ensure!(body.len() as u64 <= limit, "Membro acima do limite");
            if monitor::classify(&body).0 == "ZIP" {
                return Ok(
                    json!({"name":name,"kind":"ZIP","size":body.len(),"notice":"Arquivo compactado interno. Selecione este ZIP separadamente para consultar a estrutura."}),
                );
            }
            return inspect_content(db, est, &name, &body, None);
        }
        let mut entries = Vec::new();
        for i in 0..archive.len() {
            let entry = archive.by_index_raw(i)?;
            if !entry.is_dir() {
                entries.push(json!({"position":i,"name":entry.name(),"size":entry.size()}));
            }
        }
        result["members"] = json!(entries);
    } else if start.starts_with(b"<") {
        match xml_structure(start) {
            Ok(structure) => {
                result["structure"] = structure;
                if !access::analytics(db)? {
                    result["notice"] = json!("A estrutura está disponível. A exibição dos dados fiscais e do XML original depende da autorização documental da empresa.");
                } else if documents::readable_xml(db, raw, est)? {
                    match std::str::from_utf8(raw) {
                        Ok(xml) => result["xml"] = json!(xml),
                        Err(_) => {
                            result["notice"] = json!(
                                "Codificação do XML indisponível para a exibição do original."
                            )
                        }
                    }
                } else {
                    result["notice"] = json!("O vínculo do documento com o estabelecimento não foi confirmado para visualizar o conteúdo.");
                }
            }
            Err(err) => result["notice"] = json!(err.to_string()),
        }
    } else if kind == "SPED" {
        let mut records = BTreeMap::<String, usize>::new();
        let mut invalid = 0;
        for line in start
            .split(|&b| b == b'\n')
            .map(|l| l.trim_ascii())
            .filter(|l| !l.is_empty())
        {
            if let Some(code) = line
                .strip_prefix(b"|")
                .and_then(|l| l.split(|&b| b == b'|').next())
                .filter(|c| c.len() == 4 && c.iter().all(u8::is_ascii_alphanumeric))
            {
                *records
                    .entry(String::from_utf8_lossy(code).into_owned())
                    .or_default() += 1;
            } else {
                invalid += 1;
            }
        }
        result["records"] = json!(records);
        result["invalid_lines"] = json!(invalid);
    } else {
        result["notice"] =
            json!("O conteúdo não corresponde a um leiaute estruturado reconhecido.");
    }
    Ok(result)
}

pub fn inspect(
    db: &Connection,
    selected: Option<(&str, &[u8])>,
    sha: Option<&str>,
    member: Option<usize>,
) -> Result<Value> {
    let est: String = db
        .query_row("SELECT est FROM binding WHERE id=1", [], |r| r.get(0))
        .optional()?
        .context("Vincule a instalação ao estabelecimento para conferir os arquivos.")?;
    if let Some((name, raw)) = selected {
        ensure!(
            sha.is_none() && !raw.is_empty() && raw.len() as u64 <= queue::LIMIT,
            "Selecione um arquivo de até 8 MiB."
        );
        return inspect_content(db, &est, name, raw, member);
    }
    let sha = sha.context("Selecione um arquivo")?;
    ensure!(
        access::analytics(db)?,
        "A consulta ao conteúdo da fila depende da autorização documental da empresa."
    );
    let (name, stored, kind, size): (String, Option<Vec<u8>>, String, Option<i64>) = db.query_row(
        "SELECT q.name,COALESCE(NULLIF(q.raw,X''),a.raw),COALESCE(m.kind,''),m.size FROM queue q LEFT JOIN metadata m USING(sha) LEFT JOIN document_archive a USING(sha) WHERE q.sha=?",
        [sha], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))
    ).optional()?.context("Arquivo fora da fila desta instalação")?;
    if let Some(raw) = stored {
        return inspect_content(db, &est, &name, &raw, member);
    }
    if let Some(position) = member {
        let child: Option<(String,String, Option<Vec<u8>>)> = db.query_row(
            "SELECT f.name,f.sha,a.raw FROM receipt_members f LEFT JOIN document_archive a ON a.sha=f.sha WHERE f.parent=? AND f.position=?",
            rusqlite::params![sha,position], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?))
        ).optional()?;
        let (child_name, _, raw) = child.context("Membro ausente do recibo")?;
        let raw = raw.context("Original indisponível no acervo autorizado desta instalação.")?;
        return inspect_content(db, &est, &child_name, &raw, None);
    }
    let mut query = db.prepare(
        "SELECT position,name,layout,state FROM receipt_members WHERE parent=? ORDER BY position",
    )?;
    let entries = query.query_map([sha], |r| Ok(json!({"position":r.get::<_,usize>(0)?,"name":r.get::<_,String>(1)?,"kind":r.get::<_,String>(2)?,"state":r.get::<_,String>(3)?})))?.collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(
        json!({"name":name,"sha":sha,"kind":kind,"size":size,"members":entries,"notice":"Original de transporte liberado após o recibo. Consulte os membros disponíveis ou selecione uma cópia local para conferência."}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use zip::write::{SimpleFileOptions, ZipWriter};
    fn db() -> Connection {
        let db = queue::initialize(Connection::open_in_memory().unwrap()).unwrap();
        db.execute("INSERT INTO binding(id,est) VALUES(1,'11222333000181')", [])
            .unwrap();
        db.execute(
            "UPDATE sync_options SET analytics=1,expires=?",
            [queue::now() + 900],
        )
        .unwrap();
        db
    }
    const XML: &[u8] = b"<NFSe xmlns='urn:fixture' versao='1.00'><emit><CNPJ>11222333000181</CNPJ></emit><servico>Teste</servico></NFSe>";
    #[test]
    fn preview_never_enqueues_and_checks_structure_company_and_release() {
        let db = db();
        let analyze = |raw| inspect(&db, Some(("nome.diverso", raw)), None, None).unwrap();
        let d = analyze(XML);
        assert_eq!(d["structure"]["root"], "NFSe");
        assert_eq!(d["structure"]["groups"]["emit"], 1);
        assert_eq!(d["structure"]["namespace"], "urn:fixture");
        assert!(d["xml"].is_string());
        assert!(analyze(b"<NFe><dest><CNPJ>99999999000199</CNPJ></dest></NFe>")["xml"].is_null());
        assert!(analyze(b"<NFe><x></NFe>")["notice"].is_string());
        assert!(analyze(b"<!DOCTYPE document><NFe/>")["structure"].is_null());
        let sped = analyze(b"|0000|001|\n|C100|1|\n|C100|2|\n");
        assert_eq!(sped["records"]["C100"], 2);
        assert_eq!(
            db.query_row("SELECT count(*) FROM queue", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            0
        );
        db.execute("UPDATE sync_options SET expires=0", []).unwrap();
        let structural = analyze(XML);
        assert_eq!(structural["structure"]["root"], "NFSe");
        assert!(structural["xml"].is_null());
        assert!(inspect(&db, None, Some("documento"), None).is_err());
    }
    #[test]
    fn zip_members_survive_delivery_through_receipt_metadata() {
        let db = db();
        let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
        zip.start_file("fiscal/nota.xml", SimpleFileOptions::default())
            .unwrap();
        zip.write_all(XML).unwrap();
        let bytes = zip.finish().unwrap().into_inner();
        let list = inspect(&db, Some(("pacote.zip", &bytes)), None, None).unwrap();
        assert_eq!(list["members"][0]["name"], "fiscal/nota.xml");
        assert_eq!(
            inspect(&db, Some(("pacote.zip", &bytes)), None, Some(0)).unwrap()["structure"]["root"],
            "NFSe"
        );
        db.execute(
            "INSERT INTO queue(sha,name,raw) VALUES('lote','pacote.zip',NULL)",
            [],
        )
        .unwrap();
        db.execute("INSERT INTO receipt_members VALUES('lote',0,'fiscal/nota.xml','nota','NFS-e','disponivel')",[]).unwrap();
        db.execute("INSERT INTO document_archive VALUES('nota',?)", [XML])
            .unwrap();
        assert_eq!(
            inspect(&db, None, Some("lote"), None).unwrap()["members"][0]["state"],
            "disponivel"
        );
        assert!(inspect(&db, None, Some("lote"), Some(0)).unwrap()["xml"].is_string());
        assert!(inspect(&db, None, Some("lote"), Some(99)).is_err());
    }
}
