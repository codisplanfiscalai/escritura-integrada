"""Consulta incremental da CBS. A transação de reserva antecede o POST remoto."""

import asyncio
import base64
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

from .cbs_returns import MAX_BYTES
from .assisted_store import cbs_file, environment
from .core import DomainError, company_row, now
from .reception_credentials import _private_file


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def profile(base, env):
    root = os.environ.get("ESCRITURA_CBS_CREDENTIALS")
    if not root or not re.fullmatch("[A-Z0-9]{8}", base):
        raise DomainError("Configure a credencial CBS da matriz neste ambiente.", 409)
    try:
        p = json.loads(
            _private_file(Path(root) / (base + "-" + environment(env) + ".json"), 32768)
        )
        from .assisted_credentials import validate

        return validate(p, env)
    except (ValueError, KeyError, TypeError, DomainError):
        raise DomainError(
            "Perfil CBS ausente ou inválido para esta matriz e ambiente.", 409
        ) from None


def fetch(url, method="GET", data=None, headers=None, raw=False):
    try:
        req = Request(url, method=method, data=data, headers=headers or {})
        with build_opener(NoRedirect()).open(req, timeout=25) as response:
            body = response.read((MAX_BYTES if raw else 65536) + 1)
            if len(body) > (MAX_BYTES if raw else 65536):
                raise ValueError()
            return body if raw else json.loads(body)
    except HTTPError as e:
        raise DomainError(
            "Serviço CBS retornou HTTP " + str(e.code) + ".",
            502,
            "remote_" + str(e.code),
        ) from None
    except (URLError, OSError, ValueError):
        raise DomainError(
            "Resposta CBS indisponível ou inválida.", 502, "remote_uncertain"
        ) from None


def download_signed(url, p):
    """Only called with the signed link returned by Receita over its authenticated API."""
    from .integrations import public_addresses
    try:
        if not isinstance(url, str) or len(url) > 16384 or any(ord(c) < 33 for c in url):
            raise ValueError()
        u = urlsplit(url)
        if (u.scheme != "https" or not u.hostname or u.port not in (None, 443)
                or u.username is not None or u.password is not None or u.fragment):
            raise ValueError()
        if p["download_hosts"]:
            if u.hostname not in p["download_hosts"]:
                raise DomainError("Host de download fora dos autorizados no perfil.", 502)
            return fetch(url, raw=True)
        if (p.get("download_mode") != "receita" or not re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", u.hostname)):
            raise ValueError()
        address = public_addresses(u.hostname)[0]
        # Pin the validated public address while checking the certificate for the original host.
        conn = http.client.HTTPSConnection(u.hostname, timeout=25)
        try:
            with socket.create_connection((address,443),timeout=25) as raw:
                conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
                path = (u.path or "/") + ("?" + u.query if u.query else "")
                conn.request("GET", path)
                response = conn.getresponse()
                if response.status != 200:
                    raise DomainError("O armazenamento da Receita recusou o download do retorno.", 502)
                body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise DomainError("O arquivo de retorno da CBS excede o tamanho aceito.", 502)
                return body
        finally:
            conn.close()
    except (ValueError, OSError, http.client.HTTPException):
        raise DomainError("Endereço de download da CBS inválido ou indisponível.", 502) from None


def token(p):
    auth = base64.b64encode(
        (p["client_id"] + ":" + p["client_secret"]).encode()
    ).decode()
    result = fetch(
        p["token_url"],
        "POST",
        b"grant_type=client_credentials",
        {
            "Authorization": "Basic " + auth,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    value = result.get("access_token") if isinstance(result, dict) else None
    if not isinstance(value, str) or not value:
        raise DomainError("A Receita não forneceu token de acesso.", 502)
    return {"Authorization": "Bearer " + value, "Content-Type": "application/json"}


def configured(db, conn, cid, base, env):
    from .assisted_credentials import row, read_secret

    saved = row(conn, cid, env)
    if saved:
        if saved["base"] != base:
            raise DomainError("Atualize a credencial para a matriz ativa.", 409)
        return read_secret(db, conn, saved)
    return profile(base, env)


def enqueue(conn, cid, env, kind, actor, db):
    if kind not in ("debito", "credito", "pagamento", "recolhimento"):
        raise DomainError("Consulta CBS inválida.")
    base = company_row(conn, cid)["tax_id"][:8]
    p = configured(db, conn, cid, base, env)
    if kind in ("pagamento", "recolhimento") and kind not in p.get("services", []):
        raise DomainError(
            "Habilite este serviço no perfil após confirmar a liberação no ambiente.",
            409,
        )
    fingerprint = hashlib.sha256(p["client_id"].encode()).hexdigest()
    old = conn.execute(
        """SELECT id FROM rtc_requests WHERE company_id=? AND env=? AND kind=? AND base=?
                        AND state IN ('fila','abrindo','aguardando','incerta')""",
        (cid, env, kind, base),
    ).fetchone()
    if old:
        return {"id": old[0]}
    # Rolling 24 hours also respects midnight limits across different server time zones.
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(
        timespec="seconds"
    )
    count = conn.execute(
        "SELECT count(*) FROM rtc_requests WHERE credential=? AND kind=? AND created>=?",
        (fingerprint, kind, cutoff),
    ).fetchone()[0]
    if count >= 4:
        raise DomainError(
            "Cota de quatro solicitações reservada nas últimas 24 horas.", 429
        )
    from .sql_support import insert_id
    rid = insert_id(conn,
        """INSERT INTO rtc_requests(company_id,base,env,kind,consumer,credential,created,state,next_try,detail,actor)
        VALUES(?,?,?,?,?,?,?,'fila',0,'',?)""",
        (cid, base, env, kind, p["consumer"], fingerprint, now(), actor),
    )
    return {"id": rid}


def step(db):
    clock = time.time()
    with db.transaction() as conn:
        conn.execute(
            """UPDATE rtc_requests SET state='incerta',detail='Confirme o tíquete antes de nova abertura.'
                      WHERE state='abrindo' AND next_try<?""",
            (clock,),
        )
        row = conn.execute(
            """SELECT * FROM rtc_requests WHERE state IN ('fila','aguardando') AND next_try<=?
                          ORDER BY next_try,id LIMIT 1""",
            (clock,),
        ).fetchone()
        if not row:
            return False
        job = dict(row)
        opening = job["state"] == "fila"
        state = "abrindo" if opening else "aguardando"
        lease = clock + 180
        conn.execute(
            "UPDATE rtc_requests SET state=?,next_try=? WHERE id=?",
            (state, lease, job["id"]),
        )
    remote_post = False
    ticket = job["ticket"]
    raw = None
    detail = ""
    try:
        with db.read() as conn:
            p = configured(db, conn, job["company_id"], job["base"], job["env"])
        if (
            hashlib.sha256(p["client_id"].encode()).hexdigest() != job["credential"]
            or p["consumer"] != job["consumer"]
        ):
            raise DomainError("A credencial desta solicitação foi alterada.", 409)
        with db.read() as conn:
            if company_row(conn, job["company_id"])["tax_id"][:8] != job["base"]:
                raise DomainError("Empresa alterada.", 409)
        headers = token(p)
        url = p["api_url"].rstrip("/")
        if opening:
            remote_post = True
            result = fetch(
                url + "/" + job["kind"] + "s/" + job["base"],
                "POST",
                b'{"urlRetorno":""}',
                headers,
            )
            ticket = result["tiqueteSolicitacao"]
            if not isinstance(ticket, str) or not re.fullmatch(
                r"[a-zA-Z0-9._-]{1,180}", ticket
            ):
                ticket = None
                raise ValueError()
            state = "aguardando"
        else:
            status = fetch(url + "/situacao/" + ticket, headers=headers)["situacao"]
            if status in ("PENDENTE", "EM_PROCESSAMENTO"):
                state = "aguardando"
            elif status in ("ERRO", "EXPIRADA"):
                state = "erro"
                detail = status
            elif status == "CONCLUIDA":
                link = fetch(url + "/download/" + ticket, headers=headers)
                if link.get("urlAssinadaExpiraEm") and datetime.fromisoformat(
                    link["urlAssinadaExpiraEm"]
                ) <= datetime.now(timezone.utc):
                    raise DomainError("Link de download expirado.", 502)
                raw = download_signed(link["urlAssinada"], p)
                state = "concluida"
            else:
                raise ValueError()
    except (DomainError, ValueError, TypeError, KeyError, AttributeError) as e:
        detail = (
            e.detail
            if isinstance(e, DomainError)
            else "Resposta incompatível com o contrato CBS."
        )
        if opening:
            state = "incerta" if remote_post else "erro"
            if getattr(e, "code", "") in (
                "remote_400",
                "remote_401",
                "remote_403",
                "remote_429",
            ):
                state = "erro"
        else:
            state = (
                "aguardando"
                if clock - datetime.fromisoformat(job["created"]).timestamp()
                < 52 * 3600
                else "erro"
            )
    with db.transaction() as conn:
        current = conn.execute(
            "SELECT * FROM rtc_requests WHERE id=? AND state=? AND next_try=?",
            (job["id"], "abrindo" if opening else "aguardando", lease),
        ).fetchone()
        if not current:
            return True
        if raw is not None:
            try:
                cbs_file(
                    conn,
                    job["company_id"],
                    job["env"],
                    job["kind"],
                    raw,
                    job["actor"],
                    ticket,
                    job["consumer"],
                    "API RFB",
                )
            except DomainError as e:
                from .assisted_store import record

                record(
                    conn,
                    job["company_id"],
                    job["env"],
                    "rejeitado",
                    raw,
                    "API RFB",
                    job["actor"],
                    ticket,
                    [],
                )
                state = "erro"
                detail = e.detail
        conn.execute(
            "UPDATE rtc_requests SET state=?,ticket=?,next_try=?,detail=? WHERE id=?",
            (state, ticket, time.time() + (300 if detail else 60), detail, job["id"]),
        )
    return True


def schedule(db):
    from .permissions import require

    clock = time.time()
    with db.transaction() as conn:
        r = conn.execute(
            "SELECT * FROM rtc_profiles WHERE hours>0 AND next_run<=? ORDER BY next_run LIMIT 1",
            (clock,),
        ).fetchone()
        if not r:
            return
        cid, env = r["company_id"], r["env"]
        conn.execute(
            "UPDATE rtc_profiles SET next_run=? WHERE company_id=? AND env=?",
            (clock + 3600 * r["hours"], cid, env),
        )
        try:
            require(conn, r["uid"], cid, "fiscal.assessments", "create")
            require(conn, r["uid"], cid, "system.companies", "edit")
        except DomainError:
            conn.execute(
                "UPDATE rtc_profiles SET hours=0 WHERE company_id=? AND env=?",
                (cid, env),
            )
            return
        for kind in ("debito", "credito"):
            try:
                enqueue(conn, cid, env, kind, "Agendamento CBS", db)
            except DomainError as error:
                if error.status != 429:
                    raise


async def run(db):
    import logging
    from .assisted_ibs import step as ibs_step
    from .assisted_receipts import backfill

    while True:
        try:
            await asyncio.to_thread(schedule, db)
            busy = await asyncio.to_thread(step, db)
            indexed = await asyncio.to_thread(backfill, db)
            busy = await asyncio.to_thread(ibs_step, db) or busy
        except Exception:
            logging.getLogger(__name__).error(
                "Falha interna no processamento da apuração assistida."
            )
            busy = indexed = False
        await asyncio.sleep(1 if busy or indexed else 5)
