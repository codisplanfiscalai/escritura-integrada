use crate::{access, documents, local_api, monitor, queue};
use rusqlite::{params, Connection};
const BASE: &str = include_str!("../../../../tests/fixtures/nfe_ficticia.xml");
#[test]
fn protected_setup_document_math_and_out_of_order_event() {
    let db = Connection::open_in_memory().unwrap();
    db.execute_batch("PRAGMA foreign_keys=ON;CREATE TABLE binding(id INTEGER PRIMARY KEY,est TEXT); INSERT INTO binding VALUES(1,'12345678000195');CREATE TABLE queue(sha TEXT PRIMARY KEY,name TEXT,raw BLOB,receipt TEXT,next INTEGER DEFAULT 0,delivered INTEGER,error TEXT);").unwrap();
    db.execute_batch(monitor::SCHEMA).unwrap();
    db.execute_batch(access::SCHEMA).unwrap();
    let profile = std::env::temp_dir().join(format!("escritura-perfis-{}", uuid::Uuid::new_v4()));
    std::fs::create_dir(&profile).unwrap();
    let old = Connection::open(profile.join("fila.db")).unwrap();
    old.execute_batch("CREATE TABLE local_users(login TEXT PRIMARY KEY,salt BLOB,verifier BLOB,admin INTEGER,active INTEGER); CREATE TABLE binding(id INTEGER PRIMARY KEY,est TEXT); INSERT INTO binding VALUES(1,'12345678000195');").unwrap();
    let pass = "Teste-de-migracao-93!";
    for (login, admin) in [("escritorio", true), ("consulta", false)] {
        let salt = [12u8; 16];
        let mut digest = [0; 32];
        ring::pbkdf2::derive(
            ring::pbkdf2::PBKDF2_HMAC_SHA256,
            std::num::NonZeroU32::new(600_000).unwrap(),
            &salt,
            pass.as_bytes(),
            &mut digest,
        );
        old.execute(
            "INSERT INTO local_users VALUES(?,?,?,?,1)",
            params![login, salt.to_vec(), digest.to_vec(), admin],
        )
        .unwrap();
    }
    drop(old);
    let state = crate::app_state::SharedState::new();
    state.init_with_data_dir(profile.clone()).unwrap();
    state.init_with_data_dir(profile.clone()).unwrap();
    let path = state.db_path().unwrap();
    let core = crate::db::open_connection(&path).unwrap();
    let login = |name, password| {
        crate::commands::auth::login_with_channel(&core, name, password, "desktop").unwrap()
    };
    crate::identity::lock();
    assert!(crate::identity::guard("sync:view").is_err());
    assert!(!login("escritorio", "incorreta").success);
    let admin = login("escritorio", pass);
    crate::identity::attached(&path, &admin.session_token.unwrap());
    crate::identity::guard("config:manage").unwrap();
    let cid: i64 = core
        .query_row(
            "SELECT id FROM empresas WHERE documento='12345678000195'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        crate::identity::settings_company(cid).unwrap().1,
        "12345678000195"
    );
    assert!(crate::identity::settings_company(i64::MAX).is_err());

    assert!(core
        .query_row(
            "SELECT senha_hash LIKE '$argon2%' FROM usuarios WHERE login='escritorio'",
            [],
            |r| r.get::<_, bool>(0)
        )
        .unwrap());
    let token = local_api::credential(&db, None, "ERP Fixture", "api", "create").unwrap();
    assert!(token["token"].as_str().unwrap().len() > 36);
    assert!(!local_api::settings(&db)
        .unwrap()
        .to_string()
        .contains(token["token"].as_str().unwrap()));
    crate::identity::lock();
    let viewer = login("consulta", pass);
    crate::identity::attached(&path, &viewer.session_token.unwrap());
    crate::identity::guard("sync:view").unwrap();
    assert!(crate::identity::guard("config:manage").is_err());
    assert!(crate::identity::settings_company(cid).is_err());
    core.execute(
        "UPDATE empresas SET ativo=0 WHERE documento='12345678000195'",
        [],
    )
    .unwrap();
    assert!(crate::identity::guard("sync:view").is_err());
    core.execute(
        "UPDATE empresas SET ativo=1 WHERE documento='12345678000195'",
        [],
    )
    .unwrap();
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
    crate::identity::lock();
    assert!(documents::report(&db, "2026-11").is_err());
    drop(core);
    std::fs::remove_dir_all(profile).unwrap();
}
