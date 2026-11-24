use crate::{access, documents, local_api, monitor, queue};
use rusqlite::{params, Connection};
const BASE: &str = include_str!("../../../tests/fixtures/nfe_ficticia.xml");
#[test]
fn protected_setup_document_math_and_out_of_order_event() {
    let mut db = Connection::open_in_memory().unwrap();
    db.execute_batch("PRAGMA foreign_keys=ON;CREATE TABLE binding(id INTEGER PRIMARY KEY,est TEXT); INSERT INTO binding VALUES(1,'12345678000195');CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT,next INTEGER DEFAULT 0,delivered INTEGER,error TEXT);").unwrap();
    db.execute_batch(monitor::SCHEMA).unwrap();
    db.execute_batch(access::SCHEMA).unwrap();
    access::lock();
    assert!(access::guard(false).is_err());
    access::create(&mut db, "escritorio", "Senha-admin-de-teste", true, true).unwrap();
    assert!(access::create(&mut db, "intruso", "Senha-admin-de-teste", true, true).is_err());
    assert!(access::authenticate(&mut db, "escritorio", "incorreta").is_err());
    access::authenticate(&mut db, "escritorio", "Senha-admin-de-teste").unwrap();
    access::create(&mut db, "consulta", "Senha-consulta-de-teste", false, false).unwrap();
    let token = local_api::credential(&db, None, "ERP Fixture", "api", "create").unwrap();
    assert!(token["token"].as_str().unwrap().len() > 36);
    assert!(!local_api::settings(&db)
        .unwrap()
        .to_string()
        .contains(token["token"].as_str().unwrap()));
    access::lock();
    access::authenticate(&mut db, "consulta", "Senha-consulta-de-teste").unwrap();
    assert!(access::guard(true).is_err());
    assert!(documents::summary(&db, "2026-11").is_err());
    db.execute(
        "UPDATE sync_options SET analytics=1,expires=?",
        [queue::now() + 900],
    )
    .unwrap();
    let xml=BASE.replace("<tpAmb>2","<tpAmb>1").replace("</ICMSTot>","</ICMSTot><IBSCBSTot><gCBS><vCBS>12.30</vCBS></gCBS><gIBS><vIBS>0.27</vIBS></gIBS></IBSCBSTot>");
    let key = "35261187654321000198550010000000421000000420";
    let canceled_key = key.replace("00420", "00421");
    let event=format!("<procEventoNFe xmlns='http://www.portalfiscal.inf.br/nfe'><retEvento><infEvento><tpAmb>1</tpAmb><chNFe>{canceled_key}</chNFe><tpEvento>110111</tpEvento><cStat>135</cStat></infEvento></retEvento></procEventoNFe>");
    let add = |raw: &str| {
        let tx = db.unchecked_transaction().unwrap();
        let (id, _) = monitor::enqueue(&tx, "arquivo.xml", "api:1", raw.as_bytes()).unwrap();
        tx.commit().unwrap();
        id
    };
    add(&event);
    add(&xml.replace(key, &canceled_key));
    let valid = add(&xml);
    add(&xml.replace(">\n", ">\n "));
    add(&xml.replace("12345678000195", "99999999000199"));
    let result = documents::summary(&db, "2026-11").unwrap();
    assert_eq!(result["excluded"], 1);
    assert_eq!(result["difference"]["cbs"], "-1230");
    assert_eq!(result["metrics"][1]["count"], 1);
    assert_eq!(result["metrics"][1]["cbs"], "1230");
    assert_eq!(result["metrics"][1]["ibs"], "27");
    assert!(result["metrics"][0]["cbs"].is_null());
    assert!(documents::preview(&db, &valid).unwrap()["xml"]
        .as_str()
        .unwrap()
        .contains(key));
    assert!(!documents::report(&db, "2026-11").unwrap()["rows"].is_null());
    db.execute(
        "UPDATE sync_options SET expires=?",
        params![queue::now() - 1],
    )
    .unwrap();
    assert!(documents::preview(&db, &valid).is_err());
    access::lock();
    assert!(documents::report(&db, "2026-11").is_err());
}
