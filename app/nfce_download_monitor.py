"""Monitor claims, durable receipts and independent reconciliation; no external HTTP."""
import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time

from fastapi import Body, Request

from . import nfce_browser_validation as verification
from .assisted_api import bounded
from . import intake, nfce_download_policy as policy
from .core import DomainError, digest, now, pack
from .nfce_downloads import ACTIVE_LEASE, CHANNEL, MAX_BYTES, archive, demand, finish, stamp, strict_xml, task_summary
from .operational_settings import ensure_import_allowed

BASE = "/integrations/v1/monitor"
FAILURES = {
    "nfce_portal_rate_limited":"A SVRS solicitou uma pausa.",
    "nfce_portal_unavailable":"O portal está temporariamente indisponível.",
    "nfce_interaction_required":"Aguardando intervenção na estação.",
    "nfce_access_denied":"Acesso ao documento recusado pelo portal.",
    "nfce_not_found":"Documento informado como ausente pelo portal.",
    "nfce_portal_contract_changed":"A resposta do portal mudou.",
    "nfce_certificate_unavailable":"Certificado indisponível para o processo.",
    "nfce_invalid_original":"O arquivo recebido não corresponde ao original solicitado.",
    "nfce_local_storage_full":"Espaço local insuficiente.",
    "nfce_receipt_mismatch":"O recibo, o arquivo ou o acervo divergem da tarefa.",
    "nfce_retry_exhausted":"Tentativas automáticas esgotadas.",
}


def fail(code, status=409):
    raise DomainError(FAILURES.get(code, "A reserva não está disponível para esta instalação."), status, code)


def principal_task(conn, binding, tid):
    cid, ident, est, _ = binding
    t = conn.execute("SELECT * FROM nfce_download_tasks WHERE company_id=? AND establishment=? AND installation=? AND id=?",
                     (cid, est, ident, tid)).fetchone()
    if not t: fail("nfce_scope_mismatch",404)
    return t


def lease_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def attempt(conn, binding, tid, proof, worker=None):
    cid, ident, est, _ = binding
    if not re.fullmatch("[A-Za-z0-9_-]{20,128}", proof["token"]):
        fail("nfce_lease_conflict")
    r=conn.execute("""SELECT * FROM nfce_download_attempts WHERE company_id=? AND establishment=? AND credential=?
        AND task_id=? AND generation=?""",(cid,est,ident,tid,proof["generation"])).fetchone()
    if not r or not hmac.compare_digest(r["lease_hash"],lease_digest(proof["token"])) or (worker and worker!=r["worker"]):
        fail("nfce_lease_conflict")
    return r


def live(conn, binding, task, proof, *, require_demand=True):
    cid, ident, est, _=binding
    config=policy.authorize(conn,cid,est,ident)
    if task["generation"]!=proof["generation"] or task["state"] not in ACTIVE_LEASE:
        fail("nfce_lease_conflict")
    if task["expires"]<=int(time.time()) or not task["lease_hash"]:
        fail("nfce_lease_expired")
    if require_demand and not demand(conn,task,authorized=True):
        fail("nfce_scope_mismatch",403)
    return config


def reconcile(conn,t):
    if t["state"]!="awaiting_receipt": return
    row=conn.execute("""SELECT b.protocol,b.raw,b.sha,b.state FROM intake_batches b JOIN nfce_download_attempts a
        ON a.protocol=b.protocol AND a.sha=b.sha AND a.company_id=b.company_id AND a.establishment=b.establishment
        AND a.credential=b.credential WHERE b.channel=? AND b.env='documental' AND b.company_id=? AND b.establishment=?
        AND b.credential=? AND a.task_id=? AND a.generation=? AND b.protocol=? AND b.sha=?""",
        (CHANNEL,t["company_id"],t["establishment"],t["installation"],t["id"],t["generation"],t["protocol"],t["sha"])).fetchone()
    if row and row["state"]=="fila":
        return
    file=None
    if row and row["state"]=="concluido" and digest(bytes(row["raw"]))==t["sha"]:
        children=list(conn.execute("SELECT * FROM intake_files WHERE protocol=?",(row["protocol"],)))
        if len(children)==1:
            f=children[0]
            if (f["layout"]=="nfeProc" and f["state"]=="disponivel" and f["competence"]==t["period"]
                    and f["doc"]==t["access_key"] and f["sha"]==t["sha"] and bytes(f["raw"])==bytes(row["raw"])
                    and strict_xml(bytes(f["raw"]),t["access_key"],t["period"])):
                file=archive(conn,t["company_id"],t["access_key"],t["period"],t["sha"])
    failure=None if file else {"code":"nfce_receipt_mismatch","detail":FAILURES["nfce_receipt_mismatch"]}
    finish(conn,t,"available" if file else "failed",file=file,protocol=t["protocol"],failure=failure)
    conn.execute("UPDATE nfce_download_attempts SET outcome=?,finished_at=?,error=? WHERE task_id=? AND generation=?",
                 ("available" if file else "failed",now(),pack(failure) if failure else None,t["id"],t["generation"]))


def recover(db):
    with db.read() as conn:
        ids=list(conn.execute("""SELECT t.company_id,t.id FROM nfce_download_tasks t LEFT JOIN intake_batches b ON b.protocol=t.protocol
          WHERE t.state='awaiting_receipt' AND (b.state IS NULL OR b.state<>'fila') ORDER BY t.updated_at,t.id LIMIT 40"""))
    for cid,tid in ((r[0],r[1]) for r in ids):
        with db.transaction() as conn:
            r=conn.execute("SELECT * FROM nfce_download_tasks WHERE company_id=? AND id=?",(cid,tid)).fetchone()
            if r: reconcile(conn,r)


async def run(db):
    while True:
        try:
            await asyncio.to_thread(recover, db)
            from .nfce_download_exports import cleanup
            await asyncio.to_thread(cleanup, db)
        except Exception:
            logging.getLogger(__name__).exception("Falha na manutenção da fila de NFC-e BA.")
        await asyncio.sleep(8)


def claim(conn,binding,payload):
    cid,ident,est,_=binding
    worker=payload["worker_instance_id"]
    tid=payload.get("resume_task_id")
    reply=dict(task=None,resolved_task=None,poll_after_seconds=30,server_time=now())
    if tid:
        t=principal_task(conn,binding,tid)
        if t["state"]=="awaiting_receipt":
            reconcile(conn,t)
            t=principal_task(conn,binding,tid)
        if t["state"] in ("available","awaiting_receipt","failed","canceled","not_found","blocked","awaiting_interaction") or (
                t["state"]=="waiting_retry" and t["next_at"]>time.time()):
            return reply | dict(resolved_task=task_summary(t))
    cfg=policy.authorize(conn,cid,est,ident,acquire=not tid)
    if not cfg["engine"] or cfg["runtime"].get("worker_instance_id")!=worker:
        fail("nfce_monitor_incompatible")
    clock=int(time.time())
    base="company_id=? AND establishment=? AND installation=?"
    if conn.execute("SELECT 1 FROM nfce_download_tasks WHERE "+base+" AND state IN ('leased','downloading','downloaded') AND expires>? LIMIT 1",
                    (cid,est,ident,clock)).fetchone():
        return reply
    sql="""SELECT t.* FROM nfce_download_tasks t WHERE """+base+""" AND next_at<=? AND
        (state IN ('pending','waiting_retry') OR (state IN ('leased','downloading','downloaded') AND expires<=?))
        AND EXISTS(SELECT 1 FROM nfce_download_batch_items i JOIN nfce_download_batches b ON b.id=i.batch_id
          WHERE i.task_id=t.id AND i.result='pending' AND b.control='active')"""
    args=[cid,est,ident,clock,clock]
    if tid: sql+=" AND t.id=?"; args.append(tid)
    for t in conn.execute(sql+" ORDER BY t.next_at,t.created_at,t.id",args):
        if not demand(conn,t,authorized=True): continue
        old=archive(conn,cid,t["access_key"],t["period"])
        if old:
            finish(conn,t,"available",file=old)
            if tid: return reply | dict(resolved_task=task_summary(principal_task(conn,binding,tid)))
            continue
        if t["state"] in ACTIVE_LEASE:
            conn.execute("""UPDATE nfce_download_attempts SET outcome='expired',finished_at=? WHERE task_id=? AND generation=?
                AND finished_at IS NULL""",(now(),t["id"],t["generation"]))
        if t["attempts_cycle"]>=cfg["policy"]["max_attempts"] and not tid:
            finish(conn,t,"failed",failure={"code":"nfce_retry_exhausted","detail":FAILURES["nfce_retry_exhausted"]})
            continue
        token=secrets.token_urlsafe(32)
        generation=t["generation"]+1
        expires=clock+180
        hashed=lease_digest(token)
        changed=conn.execute("""UPDATE nfce_download_tasks SET state='leased',generation=?,attempts_cycle=attempts_cycle+1,
            worker=?,lease_hash=?,expires=?,next_at=0,error=NULL,updated_at=? WHERE company_id=? AND id=? AND generation=? AND state=? AND expires<=?""",
            (generation,worker,hashed,expires,now(),cid,t["id"],t["generation"],t["state"],clock))
        if not changed.rowcount: continue
        conn.execute("""INSERT INTO nfce_download_attempts(company_id,establishment,task_id,generation,credential,worker,lease_hash,expires,started_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",(cid,est,t["id"],generation,ident,worker,hashed,expires,now()))
        active_policy={k:cfg["policy"][k] for k in ("min_interval_seconds","max_attempts","max_pending_bytes")}
        return reply | dict(task=dict(task=task_summary(principal_task(conn,binding,t["id"])),
            lease=dict(generation=generation,token=token,expires_at=stamp(expires),renew_after_seconds=30),
            policy=dict(**active_policy, version=cfg["policy_version"],engine=cfg["engine"],max_xml_bytes=MAX_BYTES,lease_seconds=180,heartbeat_seconds=30)))
    return reply


def headers(request):
    names=["x-escriture-task-id","x-escriture-lease-token","x-escriture-lease-generation"]
    fields=[request.headers.getlist(k) for k in names]
    if not any(fields): return None
    if any(len(v)!=1 for v in fields) or request.url.path!=BASE+"/files":
        fail("nfce_lease_conflict",422)
    tid,token,gen=(v[0] for v in fields)
    if not re.fullmatch("[0-9a-f]{32}",tid) or not re.fullmatch("[A-Za-z0-9_-]{20,128}",token) or not re.fullmatch("[1-9][0-9]{0,17}",gen):
        fail("nfce_lease_conflict",422)
    return tid,dict(token=token,generation=int(gen))


def receive(conn,binding,correlation,raw=None):
    tid,proof=correlation
    cid,ident,est,_=binding
    a=attempt(conn,binding,tid,proof)
    if a["protocol"]:
        if raw is not None and digest(raw)!=a["sha"]: fail("nfce_receipt_mismatch")
        return dict(protocol=a["protocol"],sha256=a["sha"],company_id=cid,establishment=est)
    t=principal_task(conn,binding,tid)
    cfg=live(conn,binding,t,proof)
    if not cfg["engine"]: fail("nfce_monitor_incompatible")
    if raw is None: return
    if a["sha"] and a["sha"] != digest(raw): fail("nfce_receipt_mismatch")
    if not strict_xml(raw,t["access_key"],t["period"]): fail("nfce_invalid_original",422)
    ensure_import_allowed(conn,cid,len(raw))
    # Same fiscal origin as a standard Monitor transfer: one rtc_file, two intake receipts.
    saved=intake.queue_original(conn,cid,ident,est,"documental","Agente",t["access_key"]+".xml",raw,channel=CHANNEL)
    conn.execute("""UPDATE nfce_download_attempts SET protocol=?,sha=?,outcome='awaiting_receipt'
        WHERE task_id=? AND generation=?""",(saved["protocol"],saved["sha256"],tid,proof["generation"]))
    conn.execute("""UPDATE nfce_download_tasks SET state='awaiting_receipt',protocol=?,sha=?,expires=0,updated_at=?
        WHERE company_id=? AND id=?""",(saved["protocol"],saved["sha256"],now(),cid,tid))
    return {k:saved[k] for k in ("protocol","sha256","company_id","establishment")}


def report(conn,binding,tid,p):
    proof=p["lease"]
    a=attempt(conn,binding,tid,proof,p["worker_instance_id"])
    t=principal_task(conn,binding,tid)
    state=p["state"]
    if t["generation"]!=proof["generation"]: fail("nfce_lease_conflict")
    if state=="receipt_observed":
        if not a["protocol"] or (p["xml_sha256"],p["protocol"])!=(a["sha"],a["protocol"]): fail("nfce_receipt_mismatch")
        reconcile(conn,t)
    elif t["state"] not in ("available","awaiting_receipt"):
        cfg=live(conn,binding,t,proof)
        if state in ("downloading","downloaded"):
            if state == "downloaded":
                if p["engine"] != cfg["engine"] or (a["sha"] and a["sha"] != p["xml_sha256"]):
                    fail("nfce_receipt_mismatch")
                conn.execute("UPDATE nfce_download_attempts SET sha=? WHERE task_id=? AND generation=?",
                             (p["xml_sha256"], tid, proof["generation"]))
            if t["state"]!="downloaded" or state=="downloaded":
                conn.execute("UPDATE nfce_download_tasks SET state=?,updated_at=? WHERE id=? AND company_id=?",(state,now(),tid,t["company_id"]))
        else:
            code=p["failure"]["code"]
            next_at=0
            if code not in FAILURES: fail("nfce_invalid_request",422)
            if code in ("nfce_portal_unavailable","nfce_portal_rate_limited"):
                state="waiting_retry"
                if t["attempts_cycle"]>=cfg["policy"]["max_attempts"]:
                    state,code="failed","nfce_retry_exhausted"
                else:
                    delay=min(3600,60*2**min(10,t["attempts_cycle"]-1))
                    next_at = min(253402300799, int(time.time()) + max(delay + secrets.randbelow(delay//5+1),
                                                                       p["failure"].get("retry_after_seconds", 0)))
            elif code=="nfce_interaction_required": state="awaiting_interaction"
            elif code=="nfce_not_found": state="not_found"
            elif code in ("nfce_certificate_unavailable","nfce_local_storage_full","nfce_access_denied"): state="blocked"
            else: state="failed"
            failure={"code":code,"detail":FAILURES[code]}
            if state in ("failed","not_found"): finish(conn,t,state,failure=failure)
            else:
                conn.execute("UPDATE nfce_download_tasks SET state=?,error=?,next_at=?,expires=0,updated_at=? WHERE company_id=? AND id=?",
                    (state,pack(failure),next_at,now(),t["company_id"],tid))
            conn.execute("UPDATE nfce_download_attempts SET outcome=?,error=?,finished_at=? WHERE task_id=? AND generation=?",
                         (state,pack(failure),now(),tid,proof["generation"]))
    return dict(task=task_summary(principal_task(conn,binding,tid)),server_time=now())


def register(app,db,access,bearer):
    @app.post(BASE+"/capabilities")
    def capabilities(request:Request, body:dict=Body(...)):
        policy.validate("Capabilities",body)
        with db.transaction() as conn:
            cid,ident,est,_=access(conn,bearer(request),True)
            conn.execute("""INSERT INTO monitor_runtime(credential,report,seen) VALUES(?,?,?) ON CONFLICT(credential) DO UPDATE
                SET report=excluded.report,seen=excluded.seen""",(ident,pack(body),int(time.time())))
            v=policy.installation(conn,cid,est,ident)
            status = {k:v[k] for k in ("enabled","compatible","reason","policy_version","browser_ready","engine")}
            if "svrs_browser_v1" in body["capabilities"]:
                status["has_demand"] = bool(v["enabled"] and verification.pending_task(conn,(cid,ident,est,None)))
            return dict(installation_id=ident,server_time=now(),nfce_ba_svrs=status)

    @app.post(BASE+"/nfce-validation/claim")
    def validation_claim(request:Request, body:dict=Body(...)):
        worker = body.get("worker_instance_id")
        if not isinstance(worker, str) or not re.fullmatch("[a-f0-9]{32}", worker):
            fail("nfce_invalid_request", 422)
        with db.transaction() as conn:
            return verification.claim(conn, access(conn,bearer(request),True), worker)

    @app.post(BASE+"/nfce-validation/original")
    async def validation_original(request:Request):
        worker = request.headers.get("X-Escriture-Worker", "")
        token = request.headers.get("X-Escriture-Validation", "")
        with db.transaction() as conn:
            verification.check(conn, access(conn,bearer(request),True), worker, token)
        raw = await bounded(request)
        with db.transaction() as conn:
            return verification.complete(conn, access(conn,bearer(request),True), worker, token, raw=raw)

    @app.post(BASE+"/nfce-validation/report")
    def validation_report(request:Request, body:dict=Body(...)):
        worker, token, code = [body.get(k) for k in ("worker_instance_id", "token", "code")]
        delay = body.get("retry_after_seconds", 0)
        if not all(isinstance(x,str) for x in (worker, token, code)) or type(delay) is not int or not 0 <= delay <= 253402300799:
            fail("nfce_invalid_request", 422)
        with db.transaction() as conn:
            return verification.complete(conn, access(conn,bearer(request),True), worker, token, error=code, retry_after=delay)

    @app.post(BASE+"/nfce-tasks/claim")
    def reserve(request:Request, body:dict=Body(...)):
        policy.validate("ClaimRequest",body)
        with db.transaction() as conn:
            return claim(conn,access(conn,bearer(request),True),body)

    @app.post(BASE+"/nfce-tasks/{tid}/renew")
    def renew(tid:str,request:Request,body:dict=Body(...)):
        policy.validate("RenewRequest",body)
        with db.transaction() as conn:
            binding=access(conn,bearer(request),True)
            attempt(conn,binding,tid,body["lease"],body["worker_instance_id"])
            t=principal_task(conn,binding,tid)
            cfg=live(conn,binding,t,body["lease"],require_demand=False)
            cancel=not demand(conn,t,authorized=True)
            expires=int(time.time())+(0 if cancel else 180)
            conn.execute("UPDATE nfce_download_tasks SET expires=? WHERE id=? AND company_id=?",(expires,tid,binding[0]))
            conn.execute("UPDATE nfce_download_attempts SET expires=? WHERE task_id=? AND generation=?",(expires,tid,t["generation"]))
            return dict(expires_at=stamp(expires),server_time=now(),cancel_requested=cancel,policy_version=cfg["policy_version"])

    @app.post(BASE+"/nfce-tasks/{tid}/report")
    def progress(tid:str,request:Request,body:dict=Body(...)):
        policy.validate("ReportRequest",body)
        with db.transaction() as conn:
            return report(conn,access(conn,bearer(request),True),tid,body)
