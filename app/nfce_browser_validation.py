"""Single-document A1 validation before a Windows station can claim an SVRS batch."""
import hmac
import json
import secrets
import time

from .core import DomainError, digest, now, pack

SCOPE = "nfce-svrs-webview2-validation-v1"
MESSAGES = {
    "nfce_certificate_unavailable": "O A1 selecionado não foi apresentado à SVRS.",
    "nfce_portal_contract_changed": "O formulário ou o download da SVRS mudou.",
    "nfce_access_denied": "O portal recusou o acesso com este certificado.",
    "nfce_interaction_required": "Conclua a interação no Monitor da estação.",
    "nfce_invalid_original": "O arquivo ou seu SHA-256 diverge da referência.",
    "nfce_portal_rate_limited": "A SVRS solicitou uma pausa.",
    "nfce_portal_unavailable": "O portal não respondeu à validação.",
    "nfce_local_storage_full": "A estação está sem espaço para o XML.",
}
TRANSIENT = {"nfce_portal_rate_limited", "nfce_portal_unavailable"}


def read(conn, cid, ident, fingerprint):
    row = conn.execute("SELECT request_hash,result_json FROM operations WHERE company_id=? AND scope=? AND key=?",
                       (cid, SCOPE, ident)).fetchone()
    return json.loads(row["result_json"]) if row and row["request_hash"] == fingerprint else {}


def save(conn, cid, ident, fingerprint, value):
    conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?)
        ON CONFLICT(company_id,scope,key) DO UPDATE SET request_hash=excluded.request_hash,result_json=excluded.result_json,
        created_at=excluded.created_at""", (cid, SCOPE, ident, fingerprint, pack(value), now()))


def pending_task(conn, binding, tid=None):
    from .nfce_downloads import demand
    cid, ident, est, _ = binding
    sql = """SELECT t.* FROM nfce_download_tasks t WHERE company_id=? AND installation=? AND establishment=?
             AND t.next_at<=? AND (state IN ('pending','waiting_retry') OR (state IN ('leased','downloading','downloaded') AND expires<=?)) AND EXISTS (SELECT 1 FROM nfce_download_batch_items i
             JOIN nfce_download_batches b ON b.id=i.batch_id WHERE i.task_id=t.id AND i.result='pending' AND b.control='active')"""
    clock = int(time.time())
    args = [cid, ident, est, clock, clock]
    if tid:
        sql += " AND t.id=?"
        args.append(tid)
    for row in conn.execute(sql+" ORDER BY t.created_at,t.id", args):
        if demand(conn, row, authorized=True):
            return row


def reference(conn, cid, est, task):
    from .assisted_store import BETA
    from .nfce_downloads import archive
    rows = conn.execute("""SELECT DISTINCT r.doc,r.period FROM rtc_rows r JOIN rtc_files f ON f.id=r.file_id
        WHERE f.company_id=? AND f.env=? AND f.kind='xml' AND r.period=? AND r.doc LIKE ?
        AND r.role IN ('emitido','recebido') ORDER BY r.doc LIMIT 12""",
        (cid, BETA, task["period"], "29____"+est+"65%"))
    for row in rows:
        found = archive(conn, cid, row["doc"], row["period"])
        if found:
            return dict(key=row["doc"], period=row["period"], source="archive", expected=found["hash"])
    return dict(key=task["access_key"], period=task["period"], source="fresh_sessions", expected=None)


def context(conn, binding, worker):
    from .nfce_download_policy import authorize
    cid, ident, est, _ = binding
    # Serialize the probe on SQLite and PostgreSQL before reading its durable state.
    conn.execute("UPDATE monitor_runtime SET seen=seen WHERE credential=?", (ident,))
    cfg = authorize(conn, cid, est, ident)
    if not cfg["browser_ready"] or cfg["runtime"].get("worker_instance_id") != worker:
        raise DomainError("Sessão Windows indisponível para esta validação.", 409, "nfce_monitor_incompatible")
    fp = cfg["runtime"]["health"]["certificate_sha256"]
    return cfg, fp, read(conn, cid, ident, fp)


def claim(conn, binding, worker):
    cfg, fp, state = context(conn, binding, worker)
    cid, ident, est, _ = binding
    clock = int(time.time())
    if state.get("verified") or max(state.get("expires", 0), state.get("next", 0)) > clock:
        return {"probe": None}
    task = pending_task(conn, binding, state.get("task"))
    if not task:
        task = pending_task(conn, binding)
        state = {}
    if not task or state.get("blocked"):
        return {"probe": None}
    if not state:
        state = reference(conn, cid, est, task) | {"task": task["id"], "attempts": 0}
    token = secrets.token_urlsafe(32)
    state.update(worker=worker, token=digest(token.encode()), expires=clock+180, error=None)
    save(conn, cid, ident, fp, state)
    return {"probe": {"key": state["key"], "period": state["period"], "token": token,
                      "min_interval_seconds": cfg["policy"]["min_interval_seconds"]}}


def check(conn, binding, worker, token):
    cfg, fp, state = context(conn, binding, worker)
    if (not token or len(token) > 128 or state.get("worker") != worker or state.get("expires", 0) <= time.time()
            or not hmac.compare_digest(state.get("token", ""), digest(token.encode()))
            or not pending_task(conn, binding, state.get("task"))):
        raise DomainError("Validação vencida ou lote sem demanda.", 409, "nfce_lease_conflict")
    return cfg, fp, state


def complete(conn, binding, worker, token, *, raw=None, error=None, retry_after=0):
    from .nfce_downloads import archive, strict_xml
    cfg, fp, s = check(conn, binding, worker, token)
    cid, ident, _, _ = binding
    clock = int(time.time())
    s.update(expires=0, next=clock+cfg["policy"]["min_interval_seconds"])
    s.pop("token", None)
    if raw is not None:
        sha = digest(raw)
        if (not strict_xml(raw, s["key"], s["period"]) or (s["expected"] and sha != s["expected"])
                or (s["source"] == "archive" and not archive(conn, cid, s["key"], s["period"], sha))):
            error = "nfce_invalid_original"
        elif s["expected"]:
            s.update(verified=True, validated_at=now(), sha256=sha, bytes=len(raw))
        else:
            s["expected"] = sha
    if error:
        if error not in MESSAGES:
            raise DomainError("Falha de validação desconhecida.", 422)
        s["attempts"] += 1
        s["error"] = error
        s["blocked"] = error not in TRANSIENT or s["attempts"] >= cfg["policy"]["max_attempts"]
        s["next"] = max(s["next"], clock+retry_after,
                        clock+min(3600, 60*2**(s["attempts"]-1)) if error in TRANSIENT else 0)
    save(conn, cid, ident, fp, s)
    return dict(verified=bool(s.get("verified")), error=error, next_at=s["next"])


def resume(conn, cid, ident):
    row = conn.execute("SELECT request_hash FROM operations WHERE company_id=? AND scope=? AND key=?",
                       (cid, SCOPE, ident)).fetchone()
    if row:
        s = read(conn, cid, ident, row[0])
        if s.get("blocked"):
            s.update(blocked=False, attempts=0, error=None)
            save(conn, cid, ident, row[0], s)
