import json
import re
from fastapi import Body, Request, UploadFile
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from .assisted_panel import history, panel
from .auxiliary import render_danfe
from .importers import _xml_tree
from .permissions import effect
from .cbs_returns import MAX_BYTES
from .assisted_store import cbs_file, environment, ibs_file, xml_file
from .assisted_sync import enqueue
from .core import DomainError, audit, company_row, digest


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
    from .sync_agent import register as register_sync
    register_sync(app, db, service, bearer)
    register_batches(app, db, service, bearer)

    @app.post("/integrations/v1/companies/{cid}/assisted/xml")
    async def xml(cid: int, env: str, request: Request):
        token = bearer(request)
        with db.transaction() as conn:
            service.authenticate(conn, token, cid, "assisted:ingest", limited=True)
        raw = await bounded(request)

        def save():
            with db.transaction() as conn:
                cred = service.authenticate(conn, token, cid, "assisted:ingest")
                from .intake import authorized_unit

                if (
                    authorized_unit(conn, cid, cred["id"])
                    != company_row(conn, cid)["tax_id"]
                ):
                    raise DomainError(
                        "Use a recepção por protocolo para este estabelecimento.", 403
                    )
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
    from .fiscal_monitor import register as register_monitor
    register_monitor(app, core.db, actor)
    register_inbox(app, core, actor, check_period)
    register_parameters(app, core.db)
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
        channel: str = "all",
        direction: str = "",
        overview: bool = False,
    ):
        check_period(request, period)
        with db.read(snapshot=True) as conn:
            return panel(conn, cid, env, period, page, query, status, source, channel, direction, overview)

    @app.get(route + "/service-books")
    def service_books(cid:int, request:Request, env:str, period:str):
        from .service_bookkeeping import assessment_basis
        check_period(request,period)
        return assessment_basis(core,cid,period,env)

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

    @app.get(route + "/document-auxiliary")
    def preview_auxiliary(cid: int, env: str, doc: str):
        from .intake import xml_environment

        env = environment(env)
        with db.read(snapshot=True) as conn:
            effect(conn,cid,'fiscal.assessments','read')
            effect(conn,cid,'fiscal.assessments','export')
            items = history(conn,cid,env,doc)
            originals = {item['hash']:item['id'] for item in items
                         if item['kind']=='xml' and item['role'] in ('emitido','recebido')}
            if not originals:
                raise DomainError('Sem XML completo para visualização neste recorte.',422,'source_unavailable')
            if len(originals)!=1:
                raise DomainError('Há versões diferentes do XML. Resolva o conflito antes de visualizar.',409,'source_conflict')
            sha,fid = next(iter(originals.items()))
            item = conn.execute('SELECT raw FROM rtc_files WHERE company_id=? AND env=? AND id=?',
                                (cid,env,fid)).fetchone()
            raw = bytes(item['raw']) if item else b''
        if not raw or digest(raw)!=sha:
            raise DomainError('O XML original não está íntegro ou disponível.',422,'source_unavailable')
        try:
            root = _xml_tree(raw)
        except ValueError:
            raise DomainError('XML original inválido.',422,'source_unavailable') from None
        if xml_environment(root) != env:
            raise DomainError('O ambiente do XML original diverge do recorte selecionado.',422,'source_unavailable')
        nfe = '{http://www.portalfiscal.inf.br/nfe}'
        cte = '{http://www.portalfiscal.inf.br/cte}'
        nfse = '{http://www.sped.fazenda.gov.br/nfse}'
        if root.tag == nfe+'nfeProc':
            info = root.find(f'{nfe}NFe/{nfe}infNFe')
            valid = info is not None and info.get('Id')=='NFe'+doc and info.get('versao')=='4.00' and info.findtext(f'{nfe}ide/{nfe}mod') in {'55','65'}
        elif root.tag == cte+'cteProc':
            info = root.find(f'{cte}CTe/{cte}infCte')
            valid = info is not None and info.get('Id')=='CTe'+doc and info.get('versao')=='4.00' and info.findtext(f'{cte}ide/{cte}mod')=='57'
        elif root.tag == nfse+'NFSe':
            info = root.find(nfse+'infNFSe')
            valid = info is not None and info.get('Id')=='NFS'+doc and root.get('versao') in {'1.00','1.01'}
        else:
            valid = False
        if not valid:
            raise DomainError('Modelo, versão ou chave do XML sem prévia fiscal compatível.',422,'renderer_not_validated')
        pdf,renderer = render_danfe(raw,document_preview=True)
        return Response(pdf,media_type='application/pdf',headers={
            'Content-Disposition': 'inline; filename="documento-fiscal.pdf"',
            'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
            'X-Document-Renderer':renderer,'X-Source-SHA256':sha,
        })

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


def register_batches(app, db, service, bearer):
    from . import intake

    path = "/integrations/v1/companies/{cid}/batches"

    @app.get(path + "/binding")
    def binding(cid: int, request: Request):
        with db.transaction() as conn:
            cred = service.authenticate(
                conn, bearer(request), cid, "assisted:ingest", limited=True
            )
            return {
                "company_id": cid,
                "establishment": intake.authorized_unit(conn, cid, cred["id"]),
                "credential": cred["id"],
            }

    @app.post(path, status_code=202)
    async def batch(
        cid: int,
        request: Request,
        establishment: str,
        env: str,
        filename: str,
        origin: str = "ERP",
    ):
        token = bearer(request)
        with db.transaction() as conn:
            service.authenticate(conn, token, cid, "assisted:ingest", limited=True)
        raw = await bounded(request)

        def save():
            with db.transaction() as conn:
                cred = service.authenticate(conn, token, cid, "assisted:ingest")
                return intake.receive(
                    conn,
                    cid,
                    cred["id"],
                    establishment,
                    environment(env),
                    origin,
                    filename,
                    raw,
                )

        return await run_in_threadpool(save)

    @app.get(path + "/{key}")
    def progress(cid: int, key: str, request: Request):
        with db.transaction() as conn:
            cred = service.authenticate(
                conn, bearer(request), cid, "assisted:ingest", limited=True
            )
            intake.authorized_unit(conn, cid, cred["id"])
            return intake.status(conn, cid, key, cred["id"])


def register_inbox(app, core, actor, check_period):
    from . import intake

    path = "/api/companies/{cid}/assisted/inbox"

    @app.get(path)
    def inbox(cid: int, env: str, offset: int = 0):
        with core.db.read() as conn:
            rows = conn.execute(
                """SELECT protocol,filename,created,origin,state,establishment
              FROM intake_batches WHERE company_id=? AND env IN (?,'documental') ORDER BY created DESC,protocol LIMIT 100 OFFSET ?""",
                (cid, environment(env), max(0, offset)),
            )
            return [dict(r) for r in rows]

    @app.get(path + "/{key}")
    def files(cid: int, key: str):
        with core.db.read() as conn:
            return intake.status(conn, cid, key)

    @app.get(path + "/{key}/original")
    def download(cid: int, key: str, position: int | None = None):
        with core.db.read() as conn:
            if position is None:
                row = conn.execute(
                    "SELECT raw,sha FROM intake_batches WHERE company_id=? AND protocol=?",
                    (cid, key),
                ).fetchone()
            else:
                row = conn.execute(
                    """SELECT f.raw,f.sha,f.layout FROM intake_files f JOIN intake_batches b ON b.protocol=f.protocol
                    WHERE b.company_id=? AND f.protocol=? AND f.position=?""",
                    (cid, key, position),
                ).fetchone()
            if not row:
                raise DomainError("Original não encontrado.", 404)
            raw = bytes(row["raw"])
            if digest(raw) != row["sha"]:
                raise DomainError("Integridade do original comprometida.", 409, "file_integrity")
            xml = position is not None and row["layout"] in intake.VERSIONS
            extension = "xml" if xml else "bin"
            return Response(
                raw,
                media_type="application/xml" if xml else "application/octet-stream",
                headers={
                    "Content-Disposition": f'attachment; filename="{row["sha"]}.{extension}"',
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    @app.post(path + "/{key}/preview")
    def preview(cid: int, key: str, request: Request, payload: dict = Body(...)):
        check_period(request, payload.get("period"))
        return intake.preview(
            core,
            cid,
            request.state.session["user"]["id"],
            actor(request),
            key,
            payload.get("positions"),
            payload.get("period"),
        )

    @app.post(path + "/{key}/reprocess")
    def reprocess(cid: int, key: str):
        with core.db.transaction() as conn:
            intake.status(conn, cid, key)
            return intake.requeue(conn, key)


def register_parameters(app, db):
    from . import intake_rules
    from .intake_txt import FIELDS
    from .core import pack
    from .permissions import require

    path = "/api/companies/{cid}/assisted/parameters"

    @app.get(path)
    def parameters(cid: int, request: Request):
        with db.read() as conn:
            require(
                conn,
                request.state.session["user"]["id"],
                cid,
                "fiscal.parameters",
                "read",
            )
            return {
                "models": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM intake_models ORDER BY family,revision DESC"
                    )
                ],
                "assignments": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM intake_assignments WHERE company_id=? ORDER BY start_date DESC",
                        (cid,),
                    )
                ],
                "layouts": [
                    dict(r)
                    for r in conn.execute(
                        "SELECT signature,version,delimiter,columns_json FROM intake_layouts WHERE company_id=?",
                        (cid,),
                    )
                ],
            }

    @app.post(path + "/{kind}")
    def configure(cid: int, kind: str, request: Request, p: dict = Body(...)):
        uid = request.state.session["user"]["id"]
        with db.transaction() as conn:
            if kind == "models":
                return intake_rules.save_model(conn, cid, uid, p)
            if kind == "assignments":
                return intake_rules.assign(conn, cid, uid, p)
            require(conn, uid, cid, "fiscal.parameters", "edit")
            if kind != "layouts":
                raise DomainError("Cadastro inexistente.", 404)
            sig, ver, sep, cols = (
                p.get("signature"),
                p.get("version"),
                p.get("delimiter"),
                p.get("columns"),
            )
            if (
                any(
                    not isinstance(x, str)
                    or not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", x)
                    for x in (sig, ver)
                )
                or sep not in (";", "|", ",")
                or not isinstance(cols, dict)
                or set(cols) != set(FIELDS)
                or any(
                    not isinstance(v, str) or not 1 <= len(v) <= 64
                    for v in cols.values()
                )
                or len(set(cols.values())) != len(cols)
            ):
                raise DomainError("Mapeamento de colunas inválido.", 422)
            result = conn.execute(
                "INSERT INTO intake_layouts VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                (cid, sig, ver, sep, pack(cols)),
            )
            if not result.rowcount:
                raise DomainError("Versão já cadastrada.", 409)
            return {"signature": sig, "version": ver}
