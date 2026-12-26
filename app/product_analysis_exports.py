"""Queue long report renders outside HTTP timeouts. Job and artifact share the company database."""

import asyncio
import json
import logging
import time
from uuid import UUID, uuid4

from fastapi import Body, Request
from fastapi.responses import Response

from .core import DomainError, now, pack
from .file_store import read_file, store_file
from .permissions import effect, require
from .product_analysis import REPORTS, params

SCOPE = "product-analysis-export-v1"
ROUTINE = "fiscal.product_analysis"
CHUNK = 8 * 1024 * 1024
log = logging.getLogger(__name__)


def action(format):
    if format not in ("xlsx", "pdf"):
        raise DomainError("Formato de arquivo inválido.")
    return "print" if format == "pdf" else "export"


def visible(data):
    return {
        k: data.get(k)
        for k in ("id", "kind", "format", "created_at", "status", "message", "filename")
    }


def get_job(conn, cid, key, uid, format):
    row = conn.execute(
        "SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?",
        (cid, SCOPE, key),
    ).fetchone()
    if row:
        job = json.loads(row["result_json"])
        if job["uid"] == uid and job["format"] == format:
            return job
    raise DomainError("Exportação não localizada.", 404)


def register_queue(app, core, base):

    @app.post(base + "/exports/{format}", status_code=202)
    def enqueue(cid: int, format: str, request: Request, payload: dict = Body(...)):
        required = action(format)
        try:
            key = str(UUID(str(payload.get("id"))))
        except ValueError:
            raise DomainError("Identificador de exportação inválido.") from None
        kind = payload.get("kind")
        raw = payload.get("filters")
        if not isinstance(kind, str) or kind not in REPORTS or not isinstance(raw, dict):
            raise DomainError("Modelo ou filtros inválidos.")
        filters = params(raw)
        if not 1900 <= int(filters["end"][:4]) <= 2199:
            raise DomainError("Exercício fora do intervalo de armazenamento de relatórios.")
        user = request.state.session["user"]
        with core.db.transaction() as conn:
            require(conn, user["id"], cid, ROUTINE, required)
            require(conn, user["id"], cid, ROUTINE, "read")
            job = dict(
                id=key,
                uid=user["id"],
                actor=user["username"],
                kind=kind,
                format=format,
                filters=raw,
                status="queued",
                created_at=now(),
                filename=f"{kind}-{filters['start']}-{filters['end']}.{format}",
            )
            inserted = conn.execute(
                "INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (cid, SCOPE, key, "queued", pack(job), job["created_at"]),
            )
            if not inserted.rowcount:
                old = get_job(conn, cid, key, user["id"], format)
                if old["kind"] != kind or old["filters"] != raw:
                    raise DomainError("Identificador reutilizado com filtros diferentes.", 409)
                return visible(old)
            return visible(job)

    @app.get(base + "/exports/{format}")
    def recent(cid: int, format: str, request: Request):
        from .sql_support import dialect

        with core.db.read() as conn:
            effect(conn, cid, ROUTINE, action(format))
            effect(conn, cid, ROUTINE, "read")
            owner = dialect(
                conn,
                "json_extract(result_json,'$.uid')=? AND json_extract(result_json,'$.format')=?",
                "(result_json::jsonb->>'uid')::bigint=? AND result_json::jsonb->>'format'=?",
            )
            rows = conn.execute(
                "SELECT result_json FROM operations WHERE company_id=? AND scope=? AND "
                + owner
                + " ORDER BY created_at DESC LIMIT 25",
                (cid, SCOPE, request.state.session["user"]["id"], format),
            )
            return [visible(json.loads(row["result_json"])) for row in rows]

    @app.get(base + "/exports/{format}/{key}/file")
    def download(cid: int, format: str, key: str, request: Request):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, action(format))
            effect(conn, cid, ROUTINE, "read")
            job = get_job(conn, cid, key, request.state.session["user"]["id"], format)
            if job["status"] != "ready":
                raise DomainError("O relatório ainda não está disponível.", 409)
            data = b"".join(read_file(conn, cid, fid)["content"] for fid in job["files"])
        return Response(
            data,
            media_type=job["mime"],
            headers={"Content-Disposition": f'inline; filename="{job["filename"]}"'},
        )


def process_one(core, build):
    # No write transaction while idle or while calculating the report.
    threshold = f"running:{int(time.time()-3600):012d}:~"
    select = """SELECT company_id,key,request_hash,result_json FROM operations WHERE scope=? AND
        (request_hash='queued' OR (request_hash LIKE 'running:%' AND request_hash<?)) ORDER BY created_at LIMIT 1"""
    with core.db.read() as conn:
        row = conn.execute(select, (SCOPE, threshold)).fetchone()
    if not row:
        return False
    cid = row["company_id"]
    job = json.loads(row["result_json"])
    lease = f"running:{int(time.time()):012d}:{uuid4()}"

    def update(conn, expected, state):
        return (
            conn.execute(
                "UPDATE operations SET request_hash=?,result_json=? WHERE company_id=? AND scope=? AND key=? AND request_hash=?",
                (state, pack(job), cid, SCOPE, row["key"], expected),
            ).rowcount
            == 1
        )

    with core.db.transaction() as conn:
        job["status"] = "running"
        if not update(conn, row["request_hash"], lease):
            return False
    try:

        def authorize(conn):
            require(conn, job["uid"], cid, ROUTINE, "read")
            require(conn, job["uid"], cid, ROUTINE, action(job["format"]))

        with core.db.read() as conn:
            authorize(conn)
        content, mime = build(core, cid, job["kind"], job["format"], job["filters"])
        with core.db.transaction() as conn:
            authorize(conn)
            job.update(status="ready", mime=mime, files=[])
            if not update(conn, lease, "saving"):
                return True
            for offset in range(0, len(content), CHUNK):
                filename = (
                    job["filename"]
                    if len(content) <= CHUNK
                    else job["filename"] + f".part{offset//CHUNK+1}"
                )
                fid = store_file(
                    core.db,
                    conn,
                    cid,
                    int(job["filters"]["end"][:4]),
                    "reports",
                    filename,
                    content[offset : offset + CHUNK],
                    job["actor"],
                )
                job["files"].append(fid)
            update(conn, "saving", "ready")
    except Exception as exc:
        log.exception("Falha na exportação analítica %s", row["key"])
        job.update(
            status="failed",
            message=(
                exc.detail
                if isinstance(exc, DomainError)
                else "Falha ao gerar o relatório. Solicite uma nova exportação."
            ),
        )
        with core.db.transaction() as conn:
            update(conn, lease, "failed")
    return True


async def run(core):
    from .product_analysis_api import build_export

    while True:
        try:
            worked = await asyncio.to_thread(process_one, core, build_export)
        except Exception:
            log.exception("Falha ao consultar fila de relatórios analíticos")
            worked = False
        if not worked:
            await asyncio.sleep(5)
