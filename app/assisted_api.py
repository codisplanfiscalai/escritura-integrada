import json
import re
from fastapi import Body, Request, UploadFile
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from .assisted_panel import history, panel
from .cbs_returns import MAX_BYTES
from .assisted_store import cbs_file, environment, ibs_file, xml_file
from .assisted_sync import enqueue
from .core import DomainError, audit, company_row


async def bounded(request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise DomainError("Arquivo excede 8 MiB.", 413)
        data.extend(chunk)
    return bytes(data)


def ingest(conn, cid, env, kind, raw, actor, origin):
    if len(raw) > MAX_BYTES:
        raise DomainError("Arquivo excede 8 MiB.", 413)
    try:
        if kind == "xml":
            fid = xml_file(conn, cid, env, raw, actor, origin)
        elif kind == "ibs":
            from .assisted_ibs import unpack

            ids = [ibs_file(conn, cid, env, item, actor) for item in unpack(raw)]
            return {"id": ids[0], "arquivos": ids}
        elif kind in ("debito", "credito", "pagamento", "recolhimento"):
            header = json.loads(raw)
            fid = cbs_file(
                conn,
                cid,
                env,
                kind,
                raw,
                actor,
                header["tiqueteSolicitacao"],
                header["niConsumidor"],
                "arquivo",
            )
        else:
            raise DomainError("Tipo de arquivo inválido.")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise DomainError(
            "Documento incompatível com a empresa, ambiente ou leiaute selecionado.",
            422,
        ) from None
    return {"id": fid}


def register_ingestion(app, db, service, bearer):
    @app.post("/integrations/v1/companies/{cid}/assisted/xml")
    async def xml(cid: int, env: str, request: Request):
        token = bearer(request)
        with db.transaction() as conn:
            service.authenticate(conn, token, cid, "assisted:ingest", limited=True)
        raw = await bounded(request)

        def save():
            with db.transaction() as conn:
                cred = service.authenticate(conn, token, cid, "assisted:ingest")
                return ingest(
                    conn,
                    cid,
                    environment(env),
                    "xml",
                    raw,
                    "integração " + str(cred["id"]),
                    "ERP",
                )

        return await run_in_threadpool(save)


def register(app, core, actor, check_period):
    db = core.db
    route = "/api/companies/{cid}/assisted"

    @app.get(route)
    def overview(
        cid: int,
        request: Request,
        env: str,
        period: str,
        page: int = 1,
        query: str = "",
        status: str = "",
        source: str = "api",
    ):
        check_period(request, period)
        with db.read(snapshot=True) as conn:
            return panel(conn, cid, env, period, page, query, status, source)

    @app.get(route + "/settings")
    def settings(cid: int, env: str):
        from .assisted_credentials import public

        with db.read() as conn:
            return public(db, conn, cid, env)

    @app.put(route + "/settings")
    def save_settings(cid: int, env: str, request: Request, payload: dict = Body(...)):
        from .assisted_credentials import save
        from .permissions import require

        with db.transaction() as conn:
            uid = request.state.session["user"]["id"]
            if payload.get("interval"):
                require(conn, uid, cid, "fiscal.assessments", "create")
            return save(db, conn, cid, env, payload, actor(request), uid)

    @app.post(route + "/ibs/enable")
    def enable_ibs(cid: int, env: str, request: Request):
        from .assisted_ibs import register_remote

        with db.read() as conn:
            return register_remote(conn, cid, environment(env))

    @app.post("/integrations/v1/companies/{cid}/assisted/ibs/{env}")
    async def ibs_callback(cid: int, env: str, request: Request):
        import hmac
        from .assisted_ibs import profile, receive

        p = profile(cid, env)
        if not hmac.compare_digest(
            p["token_contrib"].encode(),
            request.headers.get("tokenContrib", "").encode(),
        ):
            raise DomainError("Credencial IBS inválida.", 401)
        raw = await bounded(request)
        with db.transaction() as conn:
            if company_row(conn, cid)["tax_id"] != p["tax_id"]:
                raise DomainError("Perfil IBS de outra empresa.", 409)
            receive(conn, cid, env, raw)
        return {"recebido": True}

    @app.get(route + "/history")
    def evidence(cid: int, env: str, doc: str):
        with db.read() as conn:
            return history(conn, cid, env, doc)

    @app.get(route + "/files/{fid}/original")
    def original(cid: int, fid: int):
        with db.read() as conn:
            row = conn.execute(
                "SELECT raw,kind FROM rtc_files WHERE company_id=? AND id=?", (cid, fid)
            ).fetchone()
            if not row:
                raise DomainError("Arquivo não localizado.", 404)
            ext = "xml" if row["kind"] == "xml" else "json"
            return Response(
                bytes(row["raw"]),
                media_type="application/octet-stream",
                headers={
                    "Content-Disposition": f'attachment; filename="apuracao-{fid}.{ext}"'
                },
            )

    @app.post(route + "/files")
    def upload(cid: int, env: str, kind: str, request: Request, file: UploadFile):
        raw = file.file.read(MAX_BYTES + 1)
        with db.transaction() as conn:
            return ingest(
                conn, cid, environment(env), kind, raw, actor(request), "arquivo"
            )

    @app.post(route + "/requests")
    def start(cid: int, request: Request, payload: dict = Body(...)):
        with db.transaction() as conn:
            return enqueue(
                conn,
                cid,
                environment(payload.get("env")),
                payload.get("kind"),
                actor(request),
                db,
            )

    @app.post(route + "/requests/{jid}/release")
    def release(cid: int, jid: int, request: Request, payload: dict = Body(...)):
        reason = payload.get("reason")
        if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 800:
            raise DomainError("Registre a comprovação da consulta anterior.")
        with db.transaction() as conn:
            changed = conn.execute(
                """UPDATE rtc_requests SET state='erro',detail='Abertura não confirmada pelo Fisco.'
                WHERE id=? AND company_id=? AND state='incerta'""",
                (jid, cid),
            )
            if not changed.rowcount:
                raise DomainError("A solicitação não aguarda recuperação.", 409)
            audit(
                conn,
                cid,
                actor(request),
                "liberar-abertura",
                "apuracao-assistida",
                jid,
                {"reason": reason},
            )
        return {"id": jid}

    @app.post(route + "/requests/{jid}/recover")
    def recover(cid: int, jid: int, request: Request, payload: dict = Body(...)):
        ticket = payload.get("ticket", "")
        if not isinstance(ticket, str) or not re.fullmatch(
            r"[A-Za-z0-9._-]{1,180}", ticket
        ):
            raise DomainError("Informe o tíquete obtido junto à Receita.")
        with db.transaction() as conn:
            change = conn.execute(
                """UPDATE rtc_requests SET ticket=?,state='aguardando',next_try=0,detail=''
                WHERE company_id=? AND id=? AND state='incerta'""",
                (ticket, cid, jid),
            )
            if not change.rowcount:
                raise DomainError("A solicitação não aguarda recuperação.", 409)
            audit(
                conn,
                cid,
                actor(request),
                "recuperar-tiquete",
                "apuracao-assistida",
                jid,
                {"ticket": ticket},
            )
        return {"id": jid}
