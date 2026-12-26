"""Instalações do Monitor Escriture. A empresa e a unidade vêm da credencial do Escritura."""

import hashlib
import json
import secrets
import time

from fastapi import Body, Request
from starlette.concurrency import run_in_threadpool

from . import intake, monitor_settings
from .assisted_api import bounded
from .core import DomainError, audit, company_row
from .permissions import decision, require
from .reception_configuration import target_company

DDL = """
CREATE TABLE IF NOT EXISTS sync_installations (
 credential TEXT PRIMARY KEY REFERENCES integration_credentials(id) ON DELETE CASCADE,
 name TEXT NOT NULL, tax_id TEXT NOT NULL, analytics INTEGER NOT NULL DEFAULT 0,
 last_seen BIGINT NOT NULL DEFAULT 0);
"""
BASE = "/integrations/v1/monitor"
LEGACY = "/integrations/v1/sync"
ADMIN = "/api/companies/{cid}/integrations/monitor"


def register(app, db, service, bearer):
    def access(conn, token, limited=False):
        digest = hashlib.sha256(token.encode()).hexdigest()
        holder = conn.execute(
            "SELECT company_id FROM integration_credentials WHERE token_hash=?",
            (digest,),
        ).fetchone()
        if not holder:
            raise DomainError("Token do Monitor Escriture inválido.", 401)
        cid = holder[0]
        cred = service.authenticate(
            conn, token, cid, "assisted:ingest", limited=limited
        )

        if json.loads(cred["scopes"]) != ["assisted:ingest"]:
            raise DomainError("Use um token exclusivo do Monitor Escriture.", 403)
        est = intake.authorized_unit(conn, cid, cred["id"])
        # Instalações antigas com token exclusivo mantêm a fila e os recibos anteriores.
        conn.execute(
            "INSERT INTO sync_installations(credential,name,tax_id) VALUES(?,?,?) ON CONFLICT DO NOTHING",
            (cred["id"], "Monitor Escriture", est),
        )
        row = conn.execute(
            "SELECT * FROM sync_installations WHERE credential=?", (cred["id"],)
        ).fetchone()
        if row["tax_id"] != est:
            raise DomainError(
                "O estabelecimento foi alterado. Emita uma nova autorização.", 403
            )
        return cid, cred["id"], est, bool(row["analytics"])

    from . import nfce_download_monitor
    nfce_download_monitor.register(app, db, access, bearer)

    @app.get(LEGACY + "/binding", include_in_schema=False)
    @app.get(BASE + "/binding")
    def binding(request: Request):
        with db.transaction() as conn:
            cid, ident, est, analytics = access(conn, bearer(request), True)
            conn.execute(
                "UPDATE sync_installations SET last_seen=? WHERE credential=?",
                (int(time.time()), ident),
            )
            policy = conn.execute("SELECT version,policy FROM monitor_settings WHERE credential=?", (ident,)).fetchone()
            computer = conn.execute("SELECT folders FROM monitor_computers WHERE credential=?", (ident,)).fetchone()
            location = monitor_settings.location(target_company(conn, cid, est)["state"])
            return dict(
                **location,
                registered_folders=json.loads(computer["folders"]) if computer else None,
                monitor_settings=monitor_settings.effective(json.loads(policy["policy"]), location["uf"]) if policy else None,
                company_id=cid,
                company_name=company_row(conn, cid)["name"],
                establishment=est,
                installation_id=ident,
                # O Sync apaga seu acervo local quando este sinal é retirado.
                local_analytics=analytics if request.url.path == LEGACY + "/binding" else False,
                nfce_browser_validation_version=1,
                policy_ttl=900,
            )

    @app.post(BASE + "/folders")
    def report_folders(request: Request, payload: dict = Body(...)):
        platform = payload.get("platform", "windows")
        if platform not in ("windows", "linux", "macos"):
            raise DomainError("Plataforma do Monitor inválida.", 422)
        folders = monitor_settings.folder_paths(payload.get("folders"), platform)
        with db.transaction() as conn:
            _, ident, _, _ = access(conn, bearer(request), True)
            conn.execute("INSERT INTO monitor_computers(credential,folders) VALUES(?,?) "
                         "ON CONFLICT(credential) DO UPDATE SET folders=excluded.folders", (ident, json.dumps(folders)))
        return {"ok": True}

    @app.get(LEGACY + "/monitor/fiscal", include_in_schema=False)
    @app.get(BASE + "/fiscal")
    def monitor_fiscal(request: Request):
        with db.transaction() as conn:
            cid, ident, establishment, _ = access(conn, bearer(request), True)
            if request.url.path.startswith(LEGACY + "/") and conn.execute(
                "SELECT 1 FROM monitor_settings WHERE credential=?", (ident,)
            ).fetchone():
                raise DomainError("Atualize o Monitor para executar a coleta fiscal configurada no portal.", 426)
            automation = app.state.reception_automation
            target = company_row(conn, cid)["tax_id"]
            return {
                "establishment": establishment,
                "services": automation.monitor_status(conn, cid, establishment, target),
            }

    @app.post(LEGACY + "/files", status_code=202, include_in_schema=False)
    @app.post(BASE + "/files", status_code=202)
    async def upload(request: Request, filename: str):
        token = bearer(request)
        correlation = nfce_download_monitor.headers(request)

        def verify():
            with db.transaction() as conn:
                binding = access(conn, token, True)
                if correlation:
                    nfce_download_monitor.receive(conn, binding, correlation)

        await run_in_threadpool(verify)
        raw = await bounded(request)

        def save():
            with db.transaction() as conn:
                binding = access(conn, token)
                if correlation:
                    return nfce_download_monitor.receive(conn, binding, correlation, raw)
                cid, ident, est, _ = binding
                row = conn.execute(
                    """SELECT protocol,sha AS sha256,company_id,establishment FROM intake_batches
                    WHERE company_id=? AND credential=? AND establishment=? AND channel='standard' AND sha=? ORDER BY created,protocol LIMIT 1""",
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

    @app.get(LEGACY + "/receipts/{key}", include_in_schema=False)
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

    @app.get(ADMIN)
    def installations(cid: int, request: Request):
        with db.read() as conn:
            rows = conn.execute(
                """SELECT s.credential AS id,s.name,s.tax_id,s.last_seen,NULLIF(c.expires,-1) AS expires,c.revoked,m.version,m.policy,pc.folders
              FROM sync_installations s JOIN integration_credentials c ON c.id=s.credential
              LEFT JOIN monitor_settings m ON m.credential=s.credential
              LEFT JOIN monitor_computers pc ON pc.credential=s.credential
              WHERE c.company_id=? ORDER BY c.created DESC""",
                (cid,),
            )
            units = conn.execute(
                "SELECT id,name,tax_id,data_json FROM masters WHERE company_id=? AND kind='establishment' AND active=1 ORDER BY name",
                (cid,),
            )
            return {
                "installations": [dict(r, policy=json.loads(r["policy"]) if r["policy"] else None,
                                       folders=json.loads(r["folders"]) if r["folders"] else None, version=r["version"] or 0) for r in rows],
                "services": monitor_settings.SERVICES,
                "manage": decision(conn, request.state.session["user"]["id"], cid, "system.integrations", "create")["allowed"],
                "revoke": decision(conn, request.state.session["user"]["id"], cid, "system.integrations", "delete")["allowed"],
                "company": monitor_settings.location(company_row(conn, cid)["state"]) | {"tax_id": company_row(conn, cid)["tax_id"]},
                "units": [dict(id=r["id"], name=r["name"], tax_id=r["tax_id"],
                               **monitor_settings.location(json.loads(r["data_json"]).get("state"))) for r in units],
            }

    def save_policy(conn, cid, ident, tax_id, payload, version):
        if not isinstance(payload, dict):
            raise DomainError("Confira os parâmetros da instalação.", 422)
        uf = monitor_settings.location(target_company(conn, cid, tax_id)["state"])["uf"]
        monitor_settings.write(conn, ident, dict(payload, uf=uf), version)

    @app.post(ADMIN, status_code=201)
    def create(cid: int, request: Request, payload: dict = Body(...)):
        name = payload.get("name")
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 100
        ):
            raise DomainError(
                "Informe o nome da instalação do Monitor.", 422
            )
        uid = request.state.session["user"]["id"]
        with db.transaction() as conn:
            result = service.issue(
                cid,
                uid,
                ["assisted:ingest"],
                payload.get("expires_in"),
                payload.get("unit"),
                connection=conn, per_minute=payload.get("requests_per_minute"),
            )
            ident = result["id"]
            unit = intake.authorized_unit(conn, cid, ident)
            conn.execute(
                "INSERT INTO sync_installations(credential,name,tax_id) VALUES(?,?,?)",
                (ident, name.strip(), unit),
            )
            if "policy" in payload:
                save_policy(conn, cid, ident, unit, payload["policy"], 0)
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
                """SELECT c.revoked,s.tax_id,c.expires FROM integration_credentials c JOIN sync_installations s ON s.credential=c.id
                               WHERE c.company_id=? AND c.id=?""",
                (cid, ident),
            ).fetchone()
            if not row or row[0]:
                raise DomainError("Instalação indisponível.", 404)
            result = {"id": ident}
            if action == "rotate":
                # Revalida a delegação; o ID da instalação continua dono dos recibos.
                from .integrations import authorize_scope, deadline

                authorize_scope(conn, uid, cid, "assisted:ingest")
                token = secrets.token_urlsafe(32)
                expires = row["expires"]
                if "expires_in" in payload or (expires != -1 and expires <= time.time()):
                    expires = deadline(payload.get("expires_in"))
                conn.execute(
                    "UPDATE integration_credentials SET token_hash=?,user_id=?,expires=? WHERE company_id=? AND id=?",
                    (
                        hashlib.sha256(token.encode()).hexdigest(),
                        uid,
                        expires,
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
            elif action == "settings":
                save_policy(conn, cid, ident, row["tax_id"], payload.get("policy"), payload.get("version"))
            else:
                raise DomainError("Parâmetro de integração inválido.", 422)
            audit(conn, cid, str(uid), action, "monitor_escriture", ident, {})
            return result
