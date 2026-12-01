"""Instalações do sincronizador. A empresa e a unidade vêm da credencial do Escritura."""

import hashlib
import secrets
import time

from fastapi import Body, Request, Response
from starlette.concurrency import run_in_threadpool

from . import intake
from .assisted_api import bounded
from .core import DomainError, audit, company_row
from .permissions import require

DDL = """
CREATE TABLE IF NOT EXISTS sync_installations (
 credential TEXT PRIMARY KEY REFERENCES integration_credentials(id) ON DELETE CASCADE,
 name TEXT NOT NULL, tax_id TEXT NOT NULL, analytics INTEGER NOT NULL DEFAULT 0,
 last_seen BIGINT NOT NULL DEFAULT 0);
"""
BASE = "/integrations/v1/sync"
ADMIN = "/api/companies/{cid}/integrations/sync"


def register(app, db, service, bearer):
    def access(conn, token, limited=False):
        digest = hashlib.sha256(token.encode()).hexdigest()
        holder = conn.execute(
            "SELECT company_id FROM integration_credentials WHERE token_hash=?",
            (digest,),
        ).fetchone()
        if not holder:
            raise DomainError("Token do sincronizador inválido.", 401)
        cid = holder[0]
        cred = service.authenticate(
            conn, token, cid, "assisted:ingest", limited=limited
        )
        import json

        if json.loads(cred["scopes"]) != ["assisted:ingest"]:
            raise DomainError("Use um token exclusivo do sincronizador.", 403)
        est = intake.authorized_unit(conn, cid, cred["id"])
        # Instalações antigas com token exclusivo mantêm a fila e os recibos anteriores.
        conn.execute(
            "INSERT INTO sync_installations(credential,name,tax_id) VALUES(?,?,?) ON CONFLICT DO NOTHING",
            (cred["id"], "Sincronizador", est),
        )
        row = conn.execute(
            "SELECT * FROM sync_installations WHERE credential=?", (cred["id"],)
        ).fetchone()
        if row["tax_id"] != est:
            raise DomainError(
                "O estabelecimento foi alterado. Emita uma nova autorização.", 403
            )
        return cid, cred["id"], est, bool(row["analytics"])

    @app.get(BASE + "/binding")
    def binding(request: Request):
        with db.transaction() as conn:
            cid, ident, est, analytics = access(conn, bearer(request), True)
            conn.execute(
                "UPDATE sync_installations SET last_seen=? WHERE credential=?",
                (int(time.time()), ident),
            )
            return dict(
                company_id=cid,
                company_name=company_row(conn, cid)["name"],
                establishment=est,
                installation_id=ident,
                local_analytics=analytics,
                policy_ttl=900,
            )

    @app.get(BASE + "/monitor/fiscal")
    def monitor_fiscal(request: Request):
        with db.transaction() as conn:
            cid, _, establishment, _ = access(conn, bearer(request), True)
            automation = app.state.reception_automation
            target = company_row(conn, cid)["tax_id"]
            return {
                "establishment": establishment,
                "services": automation.monitor_status(conn, cid, establishment, target),
            }

    @app.post(BASE + "/files", status_code=202)
    async def upload(request: Request, filename: str):
        token = bearer(request)

        def verify():
            with db.transaction() as conn:
                access(conn, token, True)

        await run_in_threadpool(verify)
        raw = await bounded(request)

        def save():
            with db.transaction() as conn:
                cid, ident, est, _ = access(conn, token)
                row = conn.execute(
                    """SELECT protocol,sha AS sha256,company_id,establishment FROM intake_batches
                    WHERE company_id=? AND credential=? AND establishment=? AND sha=? ORDER BY created,protocol LIMIT 1""",
                    (cid, ident, est, hashlib.sha256(raw).hexdigest()),
                ).fetchone()
                result = (
                    dict(row)
                    if row
                    else intake.receive(
                        conn, cid, ident, est, "documental", "Agente", filename, raw
                    )
                )
                result.pop("env", None)
                return result

        return await run_in_threadpool(save)

    @app.get(BASE + "/receipts/{key}")
    def receipt(request: Request, key: str):
        with db.transaction() as conn:
            cid, ident, est, _ = access(conn, bearer(request), True)
            result = intake.status(conn, cid, key, ident)
            if result["establishment"] != est:
                raise DomainError("Recibo indisponível.", 404)
            result.pop("env", None)
            result["company_id"] = cid
            return result

    @app.get(BASE + "/receipts/{key}/files/{position}")
    def original(key: str, position: int, request: Request):
        with db.transaction() as conn:
            cid, ident, est, enabled = access(conn, bearer(request), True)
            if not enabled:
                raise DomainError(
                    "Apuração local desabilitada para esta instalação.", 403
                )
            row = conn.execute(
                """SELECT f.raw,f.sha FROM intake_files f JOIN intake_batches b ON b.protocol=f.protocol
                WHERE b.company_id=? AND b.credential=? AND b.establishment=? AND b.protocol=? AND f.position=?
                  AND f.state IN ('disponivel','evento') AND f.doc<>'' """,
                (cid, ident, est, key, position),
            ).fetchone()
            if not row:
                raise DomainError("Documento indisponível nesta instalação.", 404)
            return Response(
                bytes(row["raw"]),
                media_type="application/octet-stream",
                headers={"Cache-Control": "no-store", "X-Content-SHA256": row["sha"]},
            )

    @app.get(ADMIN)
    def installations(cid: int):
        with db.read() as conn:
            rows = conn.execute(
                """SELECT s.credential AS id,s.name,s.tax_id,s.analytics,s.last_seen,c.expires,c.revoked
              FROM sync_installations s JOIN integration_credentials c ON c.id=s.credential
              WHERE c.company_id=? ORDER BY c.created DESC""",
                (cid,),
            )
            units = conn.execute(
                "SELECT id,name,tax_id FROM masters WHERE company_id=? AND kind='establishment' AND active=1 ORDER BY name",
                (cid,),
            )
            return {
                "installations": [dict(r) for r in rows],
                "units": [dict(r) for r in units],
            }

    @app.post(ADMIN, status_code=201)
    def create(cid: int, request: Request, payload: dict = Body(...)):
        name = payload.get("name")
        analytics = payload.get("analytics", False)
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 100
            or type(analytics) is not bool
        ):
            raise DomainError(
                "Informe o nome da instalação e a permissão da apuração.", 422
            )
        uid = request.state.session["user"]["id"]
        with db.transaction() as conn:
            result = service.issue(
                cid,
                uid,
                ["assisted:ingest"],
                2592000,
                payload.get("unit"),
                connection=conn,
            )
            ident = result["id"]
            unit = intake.authorized_unit(conn, cid, ident)
            conn.execute(
                "INSERT INTO sync_installations(credential,name,tax_id,analytics) VALUES(?,?,?,?)",
                (ident, name.strip(), unit, int(analytics)),
            )
            return result

    @app.post(ADMIN + "/{ident}/{action}")
    def change(
        cid: int,
        ident: str,
        action: str,
        request: Request,
        payload: dict = Body(default={}),
    ):
        uid = request.state.session["user"]["id"]
        with db.transaction() as conn:
            require(
                conn,
                uid,
                cid,
                "system.integrations",
                "delete" if action == "revoke" else "create",
            )
            row = conn.execute(
                """SELECT c.revoked FROM integration_credentials c JOIN sync_installations s ON s.credential=c.id
                               WHERE c.company_id=? AND c.id=?""",
                (cid, ident),
            ).fetchone()
            if not row or row[0]:
                raise DomainError("Instalação indisponível.", 404)
            result = {"id": ident}
            if action == "rotate":
                # Revalida a delegação; o ID da instalação continua dono dos recibos.
                from .integrations import authorize_scope

                authorize_scope(conn, uid, cid, "assisted:ingest")
                token = secrets.token_urlsafe(32)
                conn.execute(
                    "UPDATE integration_credentials SET token_hash=?,user_id=?,expires=? WHERE company_id=? AND id=?",
                    (
                        hashlib.sha256(token.encode()).hexdigest(),
                        uid,
                        time.time() + 2592000,
                        cid,
                        ident,
                    ),
                )
                result["token"] = token
            elif action == "revoke":
                conn.execute(
                    "UPDATE integration_credentials SET revoked=1 WHERE company_id=? AND id=?",
                    (cid, ident),
                )
            elif action == "features" and type(payload.get("analytics")) is bool:
                conn.execute(
                    "UPDATE sync_installations SET analytics=? WHERE credential=?",
                    (int(payload["analytics"]), ident),
                )
            else:
                raise DomainError("Parâmetro de integração inválido.", 422)
            audit(conn, cid, str(uid), action, "sincronizador", ident, {})
            return result
