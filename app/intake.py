"""Caixa de entrada durável. O escopo de estabelecimento corresponde ao CNPJ do cadastro."""

import csv
import io
import zipfile
import secrets
from base64 import b64encode

from .core import DomainError, company_row, digest, ensure_open, now, period
from .assisted_store import BETA, PILOT, CTE_CANCEL_TAG, cte_cancellation, cte_cancellation_link, xml_file
from .importers import _xml_tree, parse_file, zip_members
from .permissions import require
from .intake_rules import SCHEMA, evaluate

DDL = """
CREATE TABLE IF NOT EXISTS intake_batches(
 protocol TEXT PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
 credential TEXT NOT NULL, establishment TEXT NOT NULL, env TEXT NOT NULL, origin TEXT NOT NULL,
 created TEXT NOT NULL, sha TEXT NOT NULL, raw BLOB NOT NULL, filename TEXT NOT NULL,
 state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
 channel TEXT NOT NULL DEFAULT 'standard' CHECK(channel IN ('standard','nfce_ba_svrs')),
 UNIQUE(company_id,credential,establishment,env,channel,sha));
CREATE TABLE IF NOT EXISTS intake_files(
 protocol TEXT NOT NULL REFERENCES intake_batches(protocol) ON DELETE CASCADE, position INTEGER NOT NULL,
 filename TEXT NOT NULL, sha TEXT NOT NULL, raw BLOB NOT NULL, layout TEXT NOT NULL, version TEXT NOT NULL,
 state TEXT NOT NULL, detail TEXT NOT NULL, competence TEXT NOT NULL, doc TEXT NOT NULL,
 PRIMARY KEY(protocol,position));
CREATE INDEX IF NOT EXISTS intake_pending ON intake_batches(state,created);
"""


DDL += SCHEMA
DDL += """
CREATE TABLE IF NOT EXISTS intake_bindings(
 credential TEXT PRIMARY KEY REFERENCES integration_credentials(id) ON DELETE CASCADE,
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
 unit_id INTEGER NOT NULL REFERENCES masters(id), tax_id TEXT NOT NULL);
"""


def authorized_unit(conn, cid, credential):
    row = conn.execute(
        "SELECT unit_id,tax_id FROM intake_bindings WHERE company_id=? AND credential=?",
        (cid, credential),
    ).fetchone()
    if not row:
        return company_row(conn, cid)["tax_id"]
    unit = conn.execute(
        "SELECT tax_id FROM masters WHERE company_id=? AND id=? AND kind='establishment' AND active=1",
        (cid, row["unit_id"]),
    ).fetchone()
    if not unit or unit[0] != row["tax_id"]:
        raise DomainError("Estabelecimento desativado.", 403)
    return unit[0]


def receive(conn, cid, cred, establishment, env, origin, name, raw):
    if authorized_unit(conn, cid, cred) != establishment:
        raise DomainError("Estabelecimento fora da autorização.", 403)
    if origin not in ("ERP", "Agente"):
        raise DomainError("Origem inválida.", 422)
    return queue_original(conn, cid, cred, establishment, env, origin, name, raw)


def queue_original(conn, cid, cred, establishment, env, origin, name, raw, *, report_new=False, channel="standard"):
    """Queue bytes from callers that already verified the establishment and source."""
    if (
        not 1 <= len(name) <= 240
        or any(ord(c) < 32 or c in "/\\" for c in name)
    ):
        raise DomainError("Origem ou nome de arquivo inválido.", 422)
    sha = digest(raw)
    key = secrets.token_hex(16)
    inserted = conn.execute(
        """INSERT INTO intake_batches(protocol,company_id,credential,establishment,env,origin,created,sha,raw,filename,channel,state)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,'fila') ON CONFLICT(company_id,credential,establishment,env,channel,sha) DO NOTHING""",
        (key, cid, cred, establishment, env, origin, now(), sha, raw, name, channel),
    )
    row = conn.execute(
        """SELECT protocol,sha AS sha256,establishment,company_id,env FROM intake_batches
        WHERE company_id=? AND credential=? AND establishment=? AND env=? AND channel=? AND sha=?""",
        (cid, cred, establishment, env, channel, sha),
    ).fetchone()
    return dict(row) | ({'new': inserted.rowcount == 1} if report_new else {})


VERSIONS = {
    "nfeProc": {"4.00"},
    "cteProc": {"3.00", "4.00"},
    "nf3eProc": {"1.00"},
    "nfcomProc": {"1.00"},
    "NFSe": {"1.00", "1.01"},
    "procEventoNFe": {"1.00"},
    "procEventoCTe": {"3.00", "4.00"},
}


def xml_environment(root):
    flags = {item.text.strip() for item in root.iterfind(".//{*}tpAmb") if item.text}
    return BETA if flags == {"1"} else PILOT if flags == {"2"} else None


def classify(conn, batch, raw):
    cid = batch["company_id"]
    sample = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    if sample.startswith(b"<"):
        root = _xml_tree(raw)
        layout = root.tag.split("}")[-1]
        version = root.get("versao", "")
        document_env = batch["env"]
        if document_env == "documental" and layout in VERSIONS:
            document_env = xml_environment(root)
            if not document_env:
                return layout, version, "revisao", "Ambiente ausente ou divergente no XML.", "", ""
        if version not in VERSIONS.get(layout, ()):
            return (
                layout,
                version,
                "revisao",
                "Leiaute XML ou versão sem suporte.",
                "",
                "",
            )
        if (
            layout == "procEventoNFe"
            and root.tag == "{http://www.portalfiscal.inf.br/nfe}procEventoNFe"
        ):
            key = root.findtext("{*}retEvento/{*}infEvento/{*}chNFe", "")
            candidates = conn.execute(
                """SELECT b.env,f.raw FROM intake_files f JOIN intake_batches b ON b.protocol=f.protocol
                   WHERE b.company_id=? AND b.env IN (?,'documental') AND b.establishment=? AND f.doc=?
                     AND f.state='disponivel' AND f.layout IN ('nfeProc','cteProc','nf3eProc','nfcomProc')""",
                (cid, document_env, batch["establishment"], key),
            )
            known = any(r["env"] == document_env or xml_environment(_xml_tree(bytes(r["raw"]))) == document_env for r in candidates)
            if len(key) == 44 and key[6:20] != batch["establishment"] and not known:
                return (
                    layout,
                    version,
                    "aguardando_xml",
                    "Aguardando documento para validar o destinatário.",
                    "",
                    key,
                )
        if root.tag == CTE_CANCEL_TAG:
            expected = "1" if document_env == BETA else "2"
            try:
                key, authorization, _, _ = cte_cancellation(root,expected)
            except ValueError as exc:
                return (layout,version,"revisao",str(exc),"","")
            if not cte_cancellation_link(conn,cid,document_env,key,authorization,batch["establishment"]):
                return (layout,version,"aguardando_xml","Aguardando o CT-e com o protocolo de autorização vinculado.","",key)
        company_tax = company_row(conn, cid)["tax_id"]
        origin = (
            batch["origin"]
            if batch["establishment"] == company_tax
            else batch["origin"] + " · " + batch["establishment"]
        )
        fid = xml_file(
            conn,
            cid,
            document_env,
            raw,
            batch["credential"],
            origin,
            batch["protocol"],
            establishment=batch["establishment"],
        )
        row = conn.execute(
            "SELECT doc,period,role FROM rtc_rows WHERE file_id=?", (fid,)
        ).fetchone()
        if row["role"] in ("emitido", "recebido"):
            evaluate(conn, cid, document_env, digest(raw), root, row["role"])
            pending = conn.execute(
                """SELECT f.protocol,f.position,f.raw,b.origin,b.credential,b.env FROM intake_files f JOIN intake_batches b ON b.protocol=f.protocol
                WHERE b.company_id=? AND b.env IN (?,'documental') AND b.establishment=? AND f.doc=? AND f.state='aguardando_xml'""",
                (cid, document_env, batch["establishment"], row["doc"]),
            ).fetchall()
            for event in pending:
                if event["env"] == "documental" and xml_environment(_xml_tree(bytes(event["raw"]))) != document_env:
                    continue
                try:
                    xml_file(
                        conn,
                        cid,
                        document_env,
                        bytes(event["raw"]),
                        event["credential"],
                        event["origin"],
                        event["protocol"],
                        establishment=batch["establishment"],
                        linked_key=row["doc"],
                    )
                except (ValueError, DomainError):
                    state, detail = (
                        "revisao",
                        "Evento incompatível com o XML autorizado.",
                    )
                else:
                    state, detail = "evento", ""
                conn.execute(
                    "UPDATE intake_files SET state=?,detail=? WHERE protocol=? AND position=?",
                    (state, detail, event["protocol"], event["position"]),
                )
                summarize(conn, event["protocol"])
        return (
            layout,
            version,
            ("evento" if row["role"] == "cancelamento" else "disponivel"),
            "",
            row["period"],
            row["doc"],
        )
    from . import intake_txt

    prefix = intake_txt.header(raw)
    if prefix:
        sig, ver, _ = prefix
        layout = conn.execute(
            "SELECT delimiter,columns_json FROM intake_layouts WHERE company_id=? AND signature=? AND version=?",
            (cid, sig, ver),
        ).fetchone()
        if not layout:
            return (
                sig,
                ver,
                "revisao",
                "Leiaute TXT sem cadastro para esta empresa.",
                "",
                "",
            )
        import json

        docs = intake_txt.documents(
            raw,
            dict(company_row(conn, cid)) | {"tax_id": batch["establishment"]},
            "origem.txt",
            digest(raw),
            json.loads(layout["columns_json"]),
            layout["delimiter"],
        )
        return "TXT/" + sig, ver, "disponivel", "", docs[0]["issue_date"][:7], ""
    if sample.startswith(b"|0000|"):
        result = parse_file(
            "arquivo.sped",
            raw,
            dict(company_row(conn, cid)) | {"tax_id": batch["establishment"]},
        )
        version = sample.split(b"|", 3)[2][:12].decode("ascii", "replace")
        errors = [
            issue["message"]
            for issue in result["issues"]
            if issue["severity"] == "error"
        ]
        if errors or not result["can_confirm"]:
            return (
                "EFD",
                version,
                "revisao",
                (errors or ["Sem registros importáveis."])[0],
                "",
                "",
            )
        return (
            "EFD",
            version,
            "disponivel",
            "",
            result["sped_header"]["start_date"][:7],
            "",
        )
    return "", "", "revisao", "Conteúdo sem leiaute cadastrado.", "", ""


def summarize(conn, key):
    states = [
        r[0]
        for r in conn.execute("SELECT state FROM intake_files WHERE protocol=?", (key,))
    ]
    accepted = sum(s in ("disponivel", "evento") for s in states)
    state = (
        "concluido" if accepted == len(states) else "parcial" if accepted else "revisao"
    )
    conn.execute("UPDATE intake_batches SET state=? WHERE protocol=?", (state, key))


def process(db):
    # A trava de escrita do domínio serializa workers. Kill antes do commit devolve o lote à fila.
    with db.transaction() as conn:
        batch = conn.execute(
            "SELECT * FROM intake_batches WHERE state='fila' ORDER BY created,protocol LIMIT 1"
        ).fetchone()
        if not batch:
            return False
        raw = bytes(batch["raw"])
        try:
            files = (
                list(zip_members(raw, {"members": 0, "expanded": 0}))
                if raw.startswith(b"PK")
                else [(batch["filename"], raw)]
            )
            if not files:
                raise ValueError("ZIP vazio.")
        except ValueError as exc:
            conn.execute(
                "UPDATE intake_batches SET state='revisao',detail=? WHERE protocol=?",
                (str(exc)[:300], batch["protocol"]),
            )
            return True
        for pos, (name, content) in enumerate(files, 1):
            conn.execute("SAVEPOINT intake_file")
            try:
                info = classify(conn, batch, content)
            except (csv.Error, ValueError, DomainError, KeyError) as exc:
                conn.execute("ROLLBACK TO SAVEPOINT intake_file")
                info = (
                    "",
                    "",
                    "revisao",
                    getattr(exc, "detail", "")
                    or str(exc)[:240]
                    or "Conteúdo incompatível com o CNPJ, ambiente ou protocolo.",
                    "",
                    "",
                )
            conn.execute("RELEASE SAVEPOINT intake_file")
            conn.execute(
                "INSERT INTO intake_files VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (batch["protocol"], pos, name, digest(content), content, *info),
            )
            if batch["channel"] == "standard" and info[0] == "nfeProc" and info[2] == "disponivel":
                from .reception_posting import enqueue_client
                enqueue_client(conn, batch, pos, content)
            if info[0] == 'NFSe' and info[2] == 'disponivel':
                from .service_register import capture_source
                capture_source(db, conn, batch['company_id'], content, name, info[4], batch['credential'],
                               'client', f"{batch['protocol']}:{pos}", selected=batch['establishment'])
                if xml_environment(_xml_tree(content)) == BETA:
                    from .adn_posting import enqueue as enqueue_service
                    enqueue_service(conn, batch['company_id'], batch['protocol'], pos, batch['establishment'], client=True, nfstock=batch['origin']=='NF-Stock')

        summarize(conn, batch["protocol"])
        return True


def requeue(conn, key):
    conn.execute("DELETE FROM intake_files WHERE protocol=?", (key,))
    conn.execute("UPDATE intake_batches SET state='fila',detail='' WHERE protocol=?", (key,))
    return {"protocol": key, "state": "fila"}


def status(conn, cid, key, credential=None):
    row = conn.execute(
        "SELECT protocol,credential,env,created,establishment,origin,filename,sha,state,detail FROM intake_batches WHERE company_id=? AND protocol=?",
        (cid, key),
    ).fetchone()
    if not row or (credential is not None and row["credential"] != credential):
        raise DomainError("Protocolo não encontrado.", 404)
    files = conn.execute(
        "SELECT position,filename,sha,layout,version,state,detail,competence,doc FROM intake_files WHERE protocol=? ORDER BY position",
        (key,),
    )
    items = [dict(f) for f in files]
    import json
    from collections import defaultdict

    # The received batch mode is not an assertion of fiscal environment. The
    # processed XML projection already validated environment, content and role.
    # Use exact hashes in this company's evidence; never choose a calculation
    # from arbitrary BETA/PILOTO rows with the same hash.
    environments = defaultdict(set)
    for evidence in conn.execute(
        """SELECT DISTINCT f.sha,r.env FROM intake_files f JOIN rtc_files r
        ON r.company_id=? AND r.hash=f.sha AND r.kind='xml' AND r.env IN (?,?)
        WHERE f.protocol=?""", (cid, BETA, PILOT, key)):
        environments[evidence["sha"]].add(evidence["env"])
    evaluations = {(e["sha"], e["env"]): e["result"] for e in conn.execute(
        """SELECT DISTINCT f.sha,e.env,e.result FROM intake_files f JOIN intake_evaluations e
        ON e.company_id=? AND e.sha=f.sha WHERE f.protocol=?""", (cid, key))}
    for f in items:
        known = environments[f["sha"]]
        # A pending/rejected file may share bytes with a previously accepted
        # protocol; never treat that as acceptance in the current receipt.
        verified = f["layout"] in VERSIONS and f["state"] in ("disponivel","evento")
        actual = next(iter(known)) if verified and len(known)==1 else None
        if row["env"] != "documental" and actual != row["env"]:
            actual = None
        f["document_environment"] = actual
        f["preparation_allowed"] = (row["env"] in (BETA, "documental")
            and f["state"] == "disponivel" and (actual == BETA or
                f["layout"] == "EFD" or f["layout"].startswith("TXT/")))
        e = evaluations.get((f["sha"], actual))
        f["calculated"] = json.loads(e) if e is not None else None
        if credential is None and f["layout"] in ('nfeProc', 'NFSe'):
            from .reception_posting import client_reference, job_status
            f["automatic_posting"] = job_status(conn, cid, client_reference(key, f["position"]))
    return dict(row) | {"files": items}


def preview_source(core, cid, uid, key, positions, competence):
    competence = period(competence)
    if (
        not isinstance(positions, list)
        or not 1 <= len(positions) <= 250
        or any(type(p) != int for p in positions)
    ):
        raise DomainError("Seleção inválida.", 422)
    unique = {}
    layouts = {}
    with core.db.read(snapshot=True) as conn:
        require(conn, uid, cid, "fiscal.imports", "import")
        from .reception import ensure_reception_open

        ensure_reception_open(conn, cid, competence + "-01")
        batch = status(conn, cid, key)
        if batch["env"] not in (BETA, "documental"):
            raise DomainError("Documento de teste não pode ser escriturado.", 409)
        for pos in sorted(set(positions)):
            row = conn.execute(
                "SELECT * FROM intake_files WHERE protocol=? AND position=?", (key, pos)
            ).fetchone()
            if (
                not row
                or row["state"] != "disponivel"
                or row["competence"] != competence
            ):
                raise DomainError("Arquivo indisponível ou de outra competência.", 409)
            raw, sha = bytes(row["raw"]), row["sha"]
            if digest(raw) != sha:
                raise DomainError("Integridade do original comprometida.", 409, "file_integrity")
            if batch["env"] == "documental" and row["layout"] in VERSIONS:
                try:
                    doc_env = xml_environment(_xml_tree(raw))
                except ValueError:
                    doc_env = None
                if doc_env != BETA:
                    raise DomainError("XML de teste ou ambiente não comprovado não pode ser escriturado.", 409)
            if row["doc"]:
                cancelled = conn.execute("""SELECT 1 FROM rtc_rows r JOIN rtc_files f ON f.id=r.file_id
                    WHERE f.company_id=? AND f.env=? AND r.doc=? AND r.role='cancelamento' LIMIT 1""",
                    (cid, BETA, row["doc"])).fetchone()
                if cancelled:
                    raise DomainError("Cancelamento recebido. Confira o documento.", 409)
                if row["layout"] in ("nfeProc", "cteProc", "NFSe"):
                    from .assisted_originals import reference_xml
                    raw, sha = reference_xml(conn, cid, BETA, row["doc"])
                else:
                    versions = conn.execute("""SELECT COUNT(DISTINCT f.hash) FROM rtc_files f
                        JOIN rtc_rows r ON r.file_id=f.id WHERE f.company_id=? AND f.env=?
                        AND r.doc=? AND f.kind='xml' AND r.role IN ('emitido','recebido')""",
                        (cid, BETA, row["doc"])).fetchone()[0]
                    if versions > 1:
                        raise DomainError("Versões diferentes deste leiaute exigem revisão.", 409)
            if row["layout"].startswith("TXT/"):
                import json

                sig = row["layout"][4:]
                fmt = conn.execute(
                    "SELECT columns_json,delimiter FROM intake_layouts WHERE company_id=? AND signature=? AND version=?",
                    (cid, sig, row["version"]),
                ).fetchone()
                layouts[row["sha"]] = {
                    "columns": json.loads(fmt[0]),
                    "delimiter": fmt[1],
                }
            unique[
                sha
                + (
                    ".txt"
                    if (row["layout"] == "EFD" or row["layout"].startswith("TXT/"))
                    else ".xml"
                )
            ] = raw
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, raw in sorted(unique.items()):
            archive.writestr(zipfile.ZipInfo(name), raw)
    return {
        'payload': {'filename': 'recepcao-' + key + '.zip', 'period': competence,
                    'content_base64': b64encode(stream.getvalue()).decode('ascii')},
        'intake_options': {'intake_protocol': key, 'intake_establishment': batch['establishment'], 'intake_layouts': layouts},
    }


def preview(core, cid, uid, actor, key, positions, competence):
    source = preview_source(core, cid, uid, key, positions, competence)
    return core.preview_import(cid, source['payload'], actor, intake_options=source['intake_options'])


async def run(db):
    import asyncio
    import logging

    while True:
        try:
            active = await asyncio.to_thread(process, db)
        except Exception:
            logging.getLogger(__name__).exception(
                "Não foi possível processar a caixa de entrada."
            )
            active = False
        await asyncio.sleep(0 if active else 2)
