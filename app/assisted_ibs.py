"""Notificações de arquivos do CGIBS e recuperação por parte anunciada."""

import io
import json
import os
import re
import time
import zipfile
from pathlib import Path
from urllib.parse import quote, urlsplit

from .cbs_returns import MAX_BYTES
from .assisted_store import environment, ibs_file
from .assisted_sync import fetch
from .core import DomainError, company_row, now, pack
from .reception_credentials import _private_file

DDL = """
CREATE TABLE IF NOT EXISTS rtc_ibs_parts (
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE, env TEXT NOT NULL,
 request_id TEXT NOT NULL, part TEXT NOT NULL, filename TEXT NOT NULL, state TEXT NOT NULL,
 retry REAL NOT NULL, detail TEXT NOT NULL, created TEXT NOT NULL,
 PRIMARY KEY(company_id,env,request_id,part));
"""


def profile(cid, env):
    root = os.environ.get("ESCRITURA_IBS_CREDENTIALS")
    if not root:
        raise DomainError("Perfil de integração IBS ausente.", 409)
    try:
        p = json.loads(
            _private_file(
                Path(root) / (str(cid) + "-" + environment(env) + ".json"), 32768
            )
        )
        for k in (
            "client_id",
            "client_secret",
            "token_contrib",
            "download_template",
            "registration_url",
            "webhook_url",
            "tax_id",
        ):
            if not isinstance(p[k], str) or not p[k]:
                raise ValueError()
        if len(p["token_contrib"]) < 24 or "{idArq}" not in p["download_template"]:
            raise ValueError()
        for k in ("download_template", "registration_url", "webhook_url"):
            u = urlsplit(p[k])
            if (
                u.scheme != "https"
                or not u.hostname
                or u.username
                or u.password
                or u.fragment
            ):
                raise ValueError()
        return p
    except (TypeError, KeyError, ValueError):
        raise DomainError(
            "Perfil IBS inválido. Confira as URLs do ambiente habilitado.", 409
        ) from None


def register_remote(db, conn, cid, env):
    from .assisted_ibs_settings import effective
    p = effective(db, conn, cid, env)
    if p["tax_id"] != company_row(conn, cid)["tax_id"]:
        raise DomainError("Perfil IBS de outra empresa.", 409)
    result = fetch(
        p["registration_url"],
        "POST",
        pack(
            {
                "queroHabilitar": "HAB",
                "webhookUrl": p["webhook_url"],
                "tokenContrib": p["token_contrib"],
            }
        ).encode(),
        {
            "ClientID": p["client_id"],
            "ClientSecret": p["client_secret"],
            "Content-Type": "application/json",
        },
    )
    if not isinstance(result, dict) or result.get("habilitado") != "HABILITADO":
        raise DomainError("O CGIBS não confirmou a habilitação.", 502)
    return {"habilitado": True, "data": result.get("dataHabilitacao")}


def receive(conn, cid, env, raw):
    try:
        data = json.loads(raw)
        company = company_row(conn, cid)["tax_id"]
        if data["cnpj"] != company or data["sitSolic"].upper() != "GERADA":
            raise ValueError()
        request_id = str(data["idSolic"])
        files = data["arquivos"]
        if not request_id.isascii() or not request_id.isdigit() or len(request_id) > 30:
            raise ValueError()
        if (
            not isinstance(files, list)
            or not 0 < len(files) <= 10000
            or len(files) != int(data["qtdArqVincul"])
        ):
            raise ValueError()
        ids = set()
        for f in files:
            part = str(f["idArq"])
            if (
                not re.fullmatch("[0-9]{1,30}", part)
                or part in ids
                or not isinstance(f["nomeArq"], str)
                or len(f["nomeArq"]) > 255
            ):
                raise ValueError()
            ids.add(part)
            conn.execute(
                "INSERT INTO rtc_ibs_parts VALUES(?,?,?,?,?,'pendente',0,'',?) ON CONFLICT DO NOTHING",
                (cid, env, request_id, part, f["nomeArq"], now()),
            )
        seen = {
            r["part"]: r["filename"]
            for r in conn.execute(
                "SELECT part,filename FROM rtc_ibs_parts WHERE company_id=? AND env=? AND request_id=?",
                (cid, env, request_id),
            )
        }
        if seen != {str(f["idArq"]): f["nomeArq"] for f in files}:
            raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise DomainError(
            "Notificação IBS incompatível com a empresa ou a lista de partes.", 422
        ) from None


def unpack(raw):
    if not raw.startswith(b"PK"):
        return [raw]
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members = [i for i in z.infolist() if not i.is_dir()]
            if (
                not members
                or len(members) > 100
                or sum(i.file_size for i in members) > MAX_BYTES
            ):
                raise ValueError()
            if any(not i.filename.lower().endswith(".json") for i in members):
                raise ValueError()
            return [z.read(i) for i in members]
    except (ValueError, RuntimeError, zipfile.BadZipFile, NotImplementedError):
        raise DomainError("Pacote IBS inválido ou acima de 8 MiB.", 422) from None


def step(db):
    clock = time.time()
    with db.transaction() as conn:
        part = conn.execute(
            """SELECT * FROM rtc_ibs_parts WHERE state='pendente' AND retry<=?
                             ORDER BY retry,created LIMIT 1""",
            (clock,),
        ).fetchone()
        if not part:
            return False
        key = (part["company_id"], part["env"], part["request_id"], part["part"])
        lease = clock + 180
        conn.execute(
            "UPDATE rtc_ibs_parts SET retry=? WHERE company_id=? AND env=? AND request_id=? AND part=?",
            (lease, *key),
        )
    try:
        cid, env, rid, pid = key
        from .assisted_ibs_settings import effective
        with db.read() as conn:
            p = effective(db, conn, cid, env)
        url = (
            p["download_template"]
            .replace("{idArq}", quote(pid, safe=""))
            .replace("{idSolic}", quote(rid, safe=""))
        )
        raw = fetch(
            url,
            headers={"ClientID": p["client_id"], "ClientSecret": p["client_secret"]},
            raw=True,
        )
        with db.transaction() as conn:
            if company_row(conn, cid)["tax_id"] != p["tax_id"]:
                raise DomainError("Perfil IBS de outra empresa.", 409)
            for item in unpack(raw):
                ibs_file(conn, cid, env, item, "Integração CGIBS", origin="API CGIBS")
            conn.execute(
                """UPDATE rtc_ibs_parts SET state='recebida',detail='' WHERE company_id=? AND env=?
                         AND request_id=? AND part=? AND retry=?""",
                (*key, lease),
            )
    except DomainError as e:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE rtc_ibs_parts SET retry=?,detail=? WHERE company_id=? AND env=? AND request_id=? AND part=? AND retry=?",
                (clock + 3600, e.detail, *key, lease),
            )
    return True
