"""Company-scoped BA NFC-e work, sharing a task without sharing a batch's final result."""
import json
import secrets
from datetime import datetime, timezone

from . import nfce_download_policy as policy
from .assisted_originals import XML_ORDER
from .assisted_store import BETA
from .core import DomainError, audit, digest, now, pack
from .fiscal_sources import selection
from .importers import _xml_tree
from .nfce_ba import authorized_tree, key_problem
from .permissions import decision
from .service_register import establishments

CHANNEL = "nfce_ba_svrs"
MAX_BYTES = 8 * 1024 * 1024
VERSION_NOTE = "Há originais com hashes diferentes para a mesma chave. As versões foram preservadas no acervo."
ACTIVE_LEASE = ("leased", "downloading", "downloaded")
RESULTS = ("pending", "available", "already_available", "failed", "canceled")


def stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch else None


def strict_xml(raw, key, period):
    if not raw or len(raw) > MAX_BYTES or key_problem(key, {key[6:20]}, period[:4]) or key[4:6] != period[5:7]:
        return False
    try:
        root = _xml_tree(raw)
    except ValueError:
        return False
    if not authorized_tree(root, key):
        return False
    ns = "{http://www.portalfiscal.inf.br/nfe}"
    infos = root.findall(ns+"NFe/"+ns+"infNFe")
    protocols = root.findall(ns+"protNFe/"+ns+"infProt")
    return (len(infos) == len(protocols) == 1 and root.get("versao") == infos[0].get("versao") == "4.00"
            and infos[0].findtext(ns+"ide/"+ns+"dhEmi", "")[:7] == period
            and bool(protocols[0].findtext(ns+"nProt", "").strip()))


def archive(conn, cid, key, period, sha=None):
    sql = """SELECT f.id,f.hash,f.origin,f.ticket,f.acquired,f.raw FROM rtc_files f
        WHERE f.company_id=? AND f.env=? AND f.kind='xml' AND EXISTS (
            SELECT 1 FROM rtc_rows r WHERE r.file_id=f.id AND r.doc=? AND r.role IN ('emitido','recebido'))"""
    args = [cid, BETA, key]
    result = None
    seen = set()
    order = XML_ORDER.replace("origin", "f.origin").replace("file_id", "f.id")
    for row in conn.execute(sql+" ORDER BY "+order, args):
        if row["hash"] in seen:
            continue
        raw = bytes(row["raw"])
        if digest(raw) != row["hash"] or not strict_xml(raw, key, period):
            continue
        seen.add(row["hash"])
        if result is None and (sha is None or row["hash"] == sha):
            result = {k:row[k] for k in ("id", "hash", "origin", "ticket", "acquired")}
        if result and len(seen)>1:
            break
    if result:
        result["version_note"] = VERSION_NOTE if len(seen)>1 else None
    return result


def batch_row(conn, cid, bid):
    row = conn.execute("SELECT * FROM nfce_download_batches WHERE company_id=? AND id=?", (cid, bid)).fetchone()
    if not row:
        raise DomainError("Lote indisponível.", 404)
    return row


def batch_summary(conn, row):
    counts = dict.fromkeys(RESULTS, 0)
    for v in conn.execute("SELECT result,count(*) AS n FROM nfce_download_batch_items WHERE company_id=? AND batch_id=? GROUP BY result",
                          (row["company_id"], row["id"])):
        counts[v["result"]] = v["n"]
    counts["total"] = sum(counts.values())
    names = ("id","company_id","establishment","period","requested_installation_id","control","version","created_at","updated_at","completed_at")
    return {k:row[k] for k in names} | dict(provider=CHANNEL, environment="production", counts=counts, finished=counts["pending"] == 0)


def task_summary(row):
    names = ("id","company_id","establishment","period","provider","environment","access_key","state","protocol","updated_at")
    return {k: row[k] for k in names} | dict(effective_installation_id=row["installation"], attempts_total=row["generation"],
        attempts_in_cycle=row["attempts_cycle"], next_attempt_at=stamp(row["next_at"]), last_error=json.loads(row["error"] or "null"),
        xml_sha256=row["sha"], signature_verified=False, schema_validated=False)


def demand(conn, task, *, authorized=False):
    rows = conn.execute("""SELECT DISTINCT b.requested_by FROM nfce_download_batch_items i JOIN nfce_download_batches b
        ON b.id=i.batch_id WHERE i.company_id=? AND i.task_id=? AND i.result='pending' AND b.control='active'""",
        (task["company_id"], task["id"]))
    return any(not authorized or decision(conn, r[0], task["company_id"], "fiscal.imports", "import")["allowed"] for r in rows)


def touch(conn, cid, bid):
    t = now()
    conn.execute("""UPDATE nfce_download_batches SET version=version+1,updated_at=?,
        completed_at=CASE WHEN EXISTS(SELECT 1 FROM nfce_download_batch_items WHERE batch_id=? AND result='pending')
        THEN NULL ELSE COALESCE(completed_at,?) END WHERE company_id=? AND id=?""", (t, bid, t, cid, bid))


def finish(conn, task, state, *, file=None, protocol=None, failure=None):
    cid, tid, t = task["company_id"], task["id"], now()
    fid = file["id"] if file else None
    sha = file["hash"] if file else None
    reason = pack(failure) if failure else None
    conn.execute("""UPDATE nfce_download_tasks SET state=?,archive_id=?,sha=?,protocol=?,error=?,expires=0,next_at=0,
        updated_at=? WHERE company_id=? AND id=?""", (state,fid,sha or task["sha"],protocol or task["protocol"],reason,t,cid,tid))
    batches = list(conn.execute("SELECT batch_id FROM nfce_download_batch_items WHERE company_id=? AND task_id=? AND result='pending'", (cid, tid)))
    conn.execute("""UPDATE nfce_download_batch_items SET result=?,archive_id=?,sha=?,protocol=?,reason=?,completed_at=?,
        effective_installation_id=? WHERE company_id=? AND task_id=? AND result='pending'""",
        (("available" if protocol else "already_available") if file else "failed",fid,sha,protocol,failure["detail"] if failure else file["version_note"] if file else None,t,task["installation"],cid,tid))
    for b in batches:
        touch(conn,cid,b[0])


def check_nonce(nonce):
    if not isinstance(nonce, str) or not 16 <= len(nonce) <= 128 or not nonce.isascii() or not nonce.isprintable():
        raise DomainError("Informe Idempotency-Key com 16 a 128 caracteres.", 422)


def once(conn, cid, scope, nonce, bid, body, execute):
    check_nonce(nonce)
    fingerprint = digest([bid, body])
    old = conn.execute("SELECT request_hash,result_json FROM operations WHERE company_id=? AND scope=? AND key=?",
                       (cid, scope, nonce)).fetchone()
    if old:
        if old["request_hash"] != fingerprint:
            raise DomainError("Chave de idempotência utilizada com conteúdo diferente.", 409)
        return json.loads(old["result_json"])
    result = execute()
    conn.execute("INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)",
                 (cid, scope, nonce, fingerprint, pack(result), now()))
    return result


def create(conn, cid, uid, body, nonce):
    check_nonce(nonce)
    est, pa, chosen = body["establishment"], body["period"], body["installation_id"]
    sel = dict(body["selection"])
    keys = sorted(sel.get("keys", []))
    if keys:
        sel["keys"] = keys
    fingerprint = digest(dict(body, selection=sel))
    old = conn.execute("SELECT * FROM nfce_download_batches WHERE company_id=? AND idempotency_key=?", (cid,nonce)).fetchone()
    if old:
        if old["request_hash"] != fingerprint:
            raise DomainError("Chave de idempotência usada em outra seleção.", 409)
        snap = json.loads(old["selection"])["counts"]
        return dict(batch=batch_summary(conn,old), **snap), False
    if est not in establishments(conn,cid):
        raise DomainError("Estabelecimento fora da empresa.", 404, "nfce_scope_mismatch")
    policy.authorize(conn,cid,est,chosen)
    sql, args = selection(conn,cid,pa,"svrs",keys,sel.get("q",""))
    sql += " AND substr(doc,7,14)=?"
    rows = []
    for candidate in conn.execute(sql+" ORDER BY doc", (*args,est)):
        if sel["mode"]=="all_pending" and candidate["xml_hash"] and archive(conn,cid,candidate["doc"],pa):
            continue
        rows.append(candidate)
        if len(rows)>10000:
            break
    if len(rows)>10000 or not rows or (keys and len(keys)!=len(rows)):
        raise DomainError("Seleção vazia, fora da fila ou superior a 10.000 chaves.",422,"nfce_invalid_key")
    for row in rows:
        key=row["doc"]
        problem=key_problem(key,{est},pa[:4])
        if problem or key[4:6]!=pa[-2:]:
            raise DomainError(problem or "Competência divergente da chave.",422,"nfce_invalid_key")
    bid,t=secrets.token_hex(16),now()
    conn.execute("""INSERT INTO nfce_download_batches(id,company_id,establishment,period,requested_installation_id,requested_by,
        idempotency_key,request_hash,selection,control,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'active',?,?)""",
        (bid,cid,est,pa,chosen,uid,nonce,fingerprint,pack(sel),t,t))
    counts=dict(created_tasks=0, shared_tasks=0, already_available=0)
    for pos,row in enumerate(rows,1):
        key=row["doc"]
        task=conn.execute("""SELECT * FROM nfce_download_tasks WHERE company_id=? AND establishment=?
              AND provider=? AND environment='production' AND access_key=?""",(cid,est,CHANNEL,key)).fetchone()
        existing=archive(conn,cid,key,pa) if row["xml_hash"] or (task and task["state"]=="available") else None
        tid=task["id"] if task else secrets.token_hex(16)
        effective=task["installation"] if task else chosen
        if not task:
            conn.execute("""INSERT INTO nfce_download_tasks(id,company_id,establishment,access_key,period,installation,
                state,sha,archive_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (tid,cid,est,key,pa,chosen,"available" if existing else "pending",existing["hash"] if existing else None,
                 existing["id"] if existing else None,t,t))
        elif task["state"] in ("failed","canceled","not_found","available") and not existing:
            effective=chosen
            conn.execute("""UPDATE nfce_download_tasks SET state='pending',installation=?,attempts_cycle=0,expires=0,
                next_at=0,lease_hash=NULL,sha=NULL,protocol=NULL,archive_id=NULL,error=NULL,updated_at=? WHERE company_id=? AND id=?""",
                (chosen,t,cid,tid))
        counts["already_available" if existing else "shared_tasks" if task else "created_tasks"]+=1
        conn.execute("""INSERT INTO nfce_download_batch_items(company_id,establishment,batch_id,task_id,position,result,
            effective_installation_id,origin,archive_id,sha,reason,completed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid,est,bid,tid,pos,"already_available" if existing else "pending",effective,
             row["entered_via"] or ("Receita" if row["from_receita"] else "Acervo"),existing["id"] if existing else None,
             existing["hash"] if existing else None,existing["version_note"] if existing else None,t if existing else None))
    conn.execute("UPDATE nfce_download_batches SET selection=?,completed_at=? WHERE company_id=? AND id=?",
        (pack({"selection":sel,"counts":counts}),t if counts["already_available"]==len(rows) else None,cid,bid))
    audit(conn,cid,str(uid),"start","nfce-svrs",bid,counts)
    return dict(batch=batch_summary(conn,batch_row(conn,cid,bid)),**counts), True


def action(conn,cid,uid,bid,body):
    policy.validate("BatchAction",body)
    b=batch_row(conn,cid,bid)
    if b["version"]!=body["version"] or b["control"]=="canceled":
        raise DomainError("O lote mudou ou já foi cancelado. Atualize a consulta.",409)
    act=body["action"]
    rows=list(conn.execute("""SELECT t.*,i.result FROM nfce_download_batch_items i JOIN nfce_download_tasks t ON t.id=i.task_id
        WHERE i.company_id=? AND i.batch_id=?""",(cid,bid)))
    if act in ("pause","resume","cancel"):
        control={"pause":"paused","resume":"active","cancel":"canceled"}[act]
        conn.execute("UPDATE nfce_download_batches SET control=? WHERE company_id=? AND id=?",(control,cid,bid))
        if act=="cancel":
            conn.execute("UPDATE nfce_download_batch_items SET result='canceled',completed_at=? WHERE company_id=? AND batch_id=? AND result='pending'",(now(),cid,bid))
        if act == "resume":
            from .nfce_browser_validation import resume
            for ident in {r["installation"] for r in rows if r["result"] == "pending"}:
                resume(conn, cid, ident)
        for r in rows:
            if r["result"]!="pending": continue
            if act=="resume" and r["state"] in ("blocked","awaiting_interaction","canceled"):
                conn.execute("UPDATE nfce_download_tasks SET state='pending',expires=0,next_at=0,error=NULL WHERE company_id=? AND id=?",(cid,r["id"]))
            elif act in ("pause","cancel") and not demand(conn,r) and r["state"]!="awaiting_receipt":
                conn.execute("""UPDATE nfce_download_attempts SET outcome=?,finished_at=? WHERE task_id=? AND generation=?
                    AND finished_at IS NULL""", (control, now(), r["id"], r["generation"]))
                other=conn.execute("SELECT 1 FROM nfce_download_batch_items WHERE task_id=? AND result='pending' LIMIT 1",(r["id"],)).fetchone()
                conn.execute("UPDATE nfce_download_tasks SET state=?,expires=0,lease_hash=NULL WHERE company_id=? AND id=?",
                             ("pending" if other else "canceled",cid,r["id"]))
    elif act=="retry_failed":
        ids=set(body.get("task_ids",[]))
        failed=[r for r in rows if r["result"]=="failed" and (not ids or r["id"] in ids)]
        if not failed or (ids and len(failed)!=len(ids)):
            raise DomainError("Seleção contém item que não é uma falha deste lote.",409)
        for r in failed:
            conn.execute("""UPDATE nfce_download_batch_items SET result='pending',completed_at=NULL,reason=NULL,sha=NULL,protocol=NULL,
                archive_id=NULL WHERE batch_id=? AND task_id=?""",(bid,r["id"]))
            if r["state"] in ("failed","not_found","canceled"):
                conn.execute("""UPDATE nfce_download_tasks SET state='pending',attempts_cycle=0,next_at=0,expires=0,
                    sha=NULL,protocol=NULL,archive_id=NULL,error=NULL,lease_hash=NULL WHERE company_id=? AND id=?""",(cid,r["id"]))
            elif r["state"]=="available":
                file=archive(conn,cid,r["access_key"],r["period"],r["sha"])
                if file: finish(conn,r,"available",file=file,protocol=r["protocol"])
    elif act=="reassign":
        dest=body["installation_id"]
        policy.authorize(conn,cid,b["establishment"],dest)
        for r in rows:
            if r["result"]!="pending": continue
            shared=conn.execute("""SELECT 1 FROM nfce_download_batch_items i JOIN nfce_download_batches b ON b.id=i.batch_id
                WHERE i.task_id=? AND i.batch_id<>? AND i.result='pending' AND b.control='active' LIMIT 1""",(r["id"],bid)).fetchone()
            if shared or r["state"] in (*ACTIVE_LEASE,"awaiting_receipt"):
                raise DomainError("Tarefa compartilhada, reservada ou aguardando recibo.",409,"nfce_lease_conflict")
            conn.execute("UPDATE nfce_download_tasks SET installation=?,lease_hash=NULL,expires=0 WHERE company_id=? AND id=?",(dest,cid,r["id"]))
            conn.execute("UPDATE nfce_download_batch_items SET effective_installation_id=? WHERE batch_id=? AND task_id=?",(dest,bid,r["id"]))
        conn.execute("UPDATE nfce_download_batches SET requested_installation_id=? WHERE company_id=? AND id=?",(dest,cid,bid))
    touch(conn,cid,bid)
    evidence = {"version":body["version"]}
    if act=="reassign":
        evidence.update(previous_installation=b["requested_installation_id"], installation=body["installation_id"])
    audit(conn,cid,str(uid),act,"nfce-svrs",bid,evidence)
    return batch_summary(conn,batch_row(conn,cid,bid))
