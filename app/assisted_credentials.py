"""Configuração de CBS por matriz e ambiente, com segredo criptografado."""

import json
import os
from pathlib import Path
import re
import secrets
import uuid
from urllib.parse import urlsplit

from Cryptodome.Cipher import AES
from .core import DomainError, audit, company_row, pack
from .reception_vault import CompanyA1Vault
from .assisted_store import BETA, PILOT, environment

TOKEN_URL = "https://api.receitafederal.gov.br/token"
API_URLS = {
    BETA: "https://api.receitafederal.gov.br/apuracao-cbs/v2",
    PILOT: "https://api.receitafederal.gov.br/apuracao-cbs-prr/v2",
}


def validate(p, env):
    if not isinstance(p, dict):
        raise ValueError()
    p = dict(p)
    p.setdefault("api_url", API_URLS[environment(env)])
    p.setdefault("token_url", TOKEN_URL)
    for field in ("token_url", "api_url"):
        u = urlsplit(p[field])
        if (
            u.scheme != "https"
            or not (u.hostname or "").endswith(".receitafederal.gov.br")
            or u.username
            or u.password
            or u.query
            or u.fragment
            or u.port not in (None, 443)
        ):
            raise ValueError()
    other_env = PILOT if env == BETA else BETA
    api = urlsplit(p["api_url"])
    opposite = urlsplit(API_URLS[other_env])
    if api.hostname == opposite.hostname and api.path.rstrip("/") == opposite.path:
        raise ValueError()
    if not all(
        isinstance(p[k], str) and 0 < len(p[k]) <= 2048
        for k in ("client_id", "client_secret")
    ):
        raise ValueError()
    if not re.fullmatch(r"(?:[0-9]{11}|[0-9]{14})", p["consumer"]):
        raise ValueError()
    hosts = p["download_hosts"]
    mode = p.get("download_mode", "hosts")
    if (
        not isinstance(hosts, list)
        or mode not in ("hosts", "receita")
        or (not hosts and mode != "receita")
        or len(hosts) > 12
        or any(
            not isinstance(h, str) or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", h)
            for h in hosts
        )
    ):
        raise ValueError()
    if not isinstance(p.get("services", []), list) or set(p.get("services", [])) - {
        "pagamento",
        "recolhimento",
    }:
        raise ValueError()
    return p


def row(conn, cid, env):
    return conn.execute(
        "SELECT * FROM rtc_profiles WHERE company_id=? AND env=?",
        (cid, environment(env)),
    ).fetchone()


def cipher(db, conn, cid, base, env, version, nonce, create, *, purpose="apuracao-cbs"):
    result = conn.execute("SELECT value FROM meta WHERE key='rtc_vault_id'").fetchone()
    if not result:
        if not create:
            raise DomainError("Chave da integração CBS indisponível.", 503)
        key_id = uuid.uuid4().hex
        conn.execute("INSERT INTO meta VALUES('rtc_vault_id',?)", (key_id,))
    else:
        key_id = result[0]
    key = CompanyA1Vault(db).key(key_id, create=not result and create)
    aes = AES.new(key, AES.MODE_GCM, nonce=nonce)
    aes.update(pack([purpose, cid, base, env, version]).encode())
    return aes


def read_secret(db, conn, r):
    try:
        blob = bytes(r["secret"])
        aes = cipher(
            db,
            conn,
            r["company_id"],
            r["base"],
            r["env"],
            r["version"],
            blob[:12],
            False,
        )
        return json.loads(aes.decrypt_and_verify(blob[28:], blob[12:28]))
    except (ValueError, TypeError):
        raise DomainError(
            "Credencial CBS indisponível. Confira a chave do cofre.", 503
        ) from None


def file_profile(base, env):
    root = os.environ.get("ESCRITURA_CBS_CREDENTIALS")
    if root and (Path(root) / (base + "-" + environment(env) + ".json")).is_file():
        from .assisted_sync import profile
        return profile(base, env)
    return {}


def saved_profile(db, conn, r, tax_id, env):
    if r:
        return read_secret(db, conn, r) if r["base"] == tax_id[:8] else {}
    return file_profile(tax_id[:8], env)


def public(db, conn, cid, env):
    r = row(conn, cid, env)
    tax_id = company_row(conn, cid)["tax_id"]
    p = saved_profile(db, conn, r, tax_id, env)
    fields = {k:p[k] for k in ("consumer","api_url","token_url","download_mode","download_hosts","services") if k in p}
    if not p:
        fields.update(consumer=tax_id, api_url=API_URLS[env], token_url=TOKEN_URL,
                      download_hosts=[], download_mode="receita")
    return fields | dict(version=r["version"] if r else 0, configured=bool(p),
                         interval=r["hours"] if r and p else 0)


def save(db, conn, cid, env, payload, actor, uid):
    r = row(conn, cid, env)
    version = r["version"] if r else 0
    if payload.get("version") != version:
        raise DomainError("Configuração alterada. Reabra os parâmetros.", 409)
    tax_id = company_row(conn, cid)["tax_id"]
    base = tax_id[:8]
    hours = payload.get("interval", 0)
    if hours not in (0, 8, 12, 24):
        raise DomainError("Intervalo de sincronização inválido.")
    keys = (
        "api_url",
        "token_url",
        "client_id",
        "client_secret",
        "consumer",
        "download_hosts",
        "download_mode",
        "services",
    )
    p = {k: payload[k] for k in keys if k in payload and payload[k] != ""}
    old = saved_profile(db, conn, r, tax_id, env)
    if old:
        for k in ("client_id", "client_secret"):
            if k not in p:
                p[k] = old[k]
    try:
        p = validate(p, env)
    except (ValueError, TypeError, KeyError):
        raise DomainError(
            "Confira titular, credenciais, URLs oficiais e hosts de download."
        ) from None
    nonce = secrets.token_bytes(12)
    aes = cipher(db, conn, cid, base, env, version + 1, nonce, True)
    data, tag = aes.encrypt_and_digest(pack(p).encode())
    conn.execute(
        """INSERT INTO rtc_profiles VALUES(?,?,?,?,?,?,?,0)
      ON CONFLICT(company_id,env) DO UPDATE SET base=excluded.base,version=excluded.version,
      secret=excluded.secret,hours=excluded.hours,uid=excluded.uid,next_run=0""",
        (cid, env, base, version + 1, nonce + tag + data, hours, uid),
    )
    audit(
        conn,
        cid,
        actor,
        "configurar",
        "apuracao-cbs",
        env,
        {"version": version + 1, "interval": hours},
    )
    return public(db, conn, cid, env)
