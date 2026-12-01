"""Monitor de captura da empresa sobre os protocolos da recepção documental."""
import io
import re
import zipfile

from fastapi import Query, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import intake
from .core import DomainError, audit, digest
from .reception_configuration import target_company
from .service_register import establishments

BASE = "/api/companies/{cid}/fiscal-monitor"
PAGE_SIZE = 50
EXPORT_LIMIT = 32 * 1024 * 1024


def overview(conn, cid, target, origin, status, offset, search):
    filters = ["b.company_id=?", "b.origin IN ('Agente','ERP','Monitor','NF-Stock')"]
    args = [cid]
    if target:
        target_company(conn, cid, target)
        filters.append("b.establishment=?")
        args.append(target)
    if origin:
        filters.append("b.origin=?")
        args.append(origin)
    if search.strip():
        term = search.strip()
        escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        filters.append("""(b.protocol=? OR LOWER(b.filename) LIKE LOWER(?) ESCAPE '!'
                            OR EXISTS (SELECT 1 FROM intake_files f WHERE f.protocol=b.protocol AND f.doc=?))""")
        args.extend((term.lower(), "%" + escaped + "%", term.upper()))
    where = " AND ".join(filters)
    counts = dict((r["state"], r["n"]) for r in conn.execute(
        f"SELECT state,COUNT(*) AS n FROM intake_batches b WHERE {where} GROUP BY state", args))
    if status:
        where += " AND b.state=?"
        args = [*args, status]
    rows = conn.execute(
        f"""SELECT b.protocol,b.created,b.filename,b.establishment,b.origin,b.state,b.detail,s.name AS installation
            FROM intake_batches b LEFT JOIN sync_installations s ON b.origin='Agente' AND s.credential=b.credential
            WHERE {where} ORDER BY created DESC,protocol DESC LIMIT ? OFFSET ?""",
        [*args, PAGE_SIZE + 1, offset]).fetchall()
    sources = conn.execute("SELECT DISTINCT origin FROM intake_batches WHERE company_id=? AND origin IN ('Agente','ERP','Monitor','NF-Stock') ORDER BY origin", (cid,))
    return {"rows": [dict(r) for r in rows[:PAGE_SIZE]], "more": len(rows) > PAGE_SIZE,
            "counts": counts, "establishments": sorted(establishments(conn, cid)), "sources": [r[0] for r in sources]}


def xml_archive(conn, cid, protocols):
    if (not isinstance(protocols, list) or not 1 <= len(protocols) <= PAGE_SIZE
            or any(not isinstance(k, str) or not re.fullmatch("[0-9a-f]{32}", k) for k in protocols)):
        raise DomainError("Selecione até 50 protocolos para exportar.", 422)
    keys = sorted(set(protocols))
    marks = ",".join("?" for _ in keys)
    if conn.execute(f"SELECT COUNT(*) FROM intake_batches WHERE company_id=? AND origin IN ('Agente','ERP','Monitor','NF-Stock') AND protocol IN ({marks})",
                    [cid, *keys]).fetchone()[0] != len(keys):
        raise DomainError("Protocolo indisponível nesta empresa.", 404)
    layouts = sorted(intake.VERSIONS)
    rows = conn.execute(
        f"""SELECT b.establishment,f.protocol,f.position,f.competence,f.sha,LENGTH(f.raw) AS size
            FROM intake_batches b JOIN intake_files f ON f.protocol=b.protocol
            WHERE b.company_id=? AND b.protocol IN ({marks}) AND f.state IN ('disponivel','evento')
              AND f.layout IN ({','.join('?' for _ in layouts)}) ORDER BY b.establishment,f.protocol,f.position""",
        [cid, *keys, *layouts]).fetchall()
    if not rows:
        raise DomainError("Os protocolos selecionados ainda não têm XMLs disponíveis.", 409)
    if sum(r["size"] for r in rows) > EXPORT_LIMIT:
        raise DomainError("Selecione menos protocolos. Os XMLs excedem 32 MiB.", 413)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for r in rows:
            raw = bytes(conn.execute("SELECT raw FROM intake_files WHERE protocol=? AND position=?",
                                     (r["protocol"], r["position"])).fetchone()[0])
            if digest(raw) != r["sha"]:
                raise DomainError("O XML armazenado diverge do hash de recepção.", 409)
            period = r["competence"] if re.fullmatch(r"[0-9]{4}-[0-9]{2}", r["competence"]) else "sem-competencia"
            est = r["establishment"]
            if not re.fullmatch("[A-Z0-9]{12}[0-9]{2}", est):
                raise DomainError("Estabelecimento do protocolo inválido.", 409)
            archive.writestr(f"{est}/{period}/{r['protocol']}-{r['position']}.xml", raw)
    return out.getvalue()


def register(app, db, actor):
    from .assisted_api import bounded

    @app.get(BASE)
    def monitor(cid: int, target: str = "", origin: str = "", status: str = "", offset: int = Query(0, ge=0),
                search: str = Query("", max_length=240)):
        with db.read(snapshot=True) as conn:
            return overview(conn, cid, target, origin, status, offset, search)

    @app.post(BASE + "/files", status_code=202)
    async def upload(cid: int, request: Request, target: str, filename: str):
        raw = await bounded(request)
        if not raw or not filename.lower().endswith((".xml", ".zip")):
            raise DomainError("Selecione um arquivo XML ou ZIP com conteúdo.", 422)

        def save():
            with db.transaction() as conn:
                if not target:
                    raise DomainError("Selecione o estabelecimento.", 422)
                target_company(conn, cid, target)
                result = intake.queue_original(conn, cid, "monitor-manual", target, "documental",
                                               "Monitor", filename, raw)
                audit(conn, cid, actor(request), "receive", "monitor-fiscal", result["protocol"], {"sha": result["sha256"]})
                return result
        return await run_in_threadpool(save)

    @app.post(BASE + "/{key}/retry")
    def retry(cid: int, key: str, request: Request):
        with db.transaction() as conn:
            current = conn.execute("SELECT state FROM intake_batches WHERE company_id=? AND origin IN ('Agente','ERP','Monitor') AND protocol=?",
                                   (cid, key)).fetchone()
            if not current:
                raise DomainError("Protocolo indisponível nesta empresa.", 404)
            if current["state"] not in {"revisao", "parcial"}:
                raise DomainError("Somente protocolos em revisão podem ser reprocessados.", 409)
            audit(conn, cid, actor(request), "retry", "monitor-fiscal", key, {"state": current["state"]})
            return intake.requeue(conn, key)

    @app.get(BASE + "/archive")
    def archive(cid: int, protocols: list[str] = Query(...)):
        with db.read(snapshot=True) as conn:
            raw = xml_archive(conn, cid, protocols)
        return Response(raw, media_type="application/zip", headers={
            "Content-Disposition": 'attachment; filename="monitor-fiscal.zip"', "Cache-Control": "no-store"})
