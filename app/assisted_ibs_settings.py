"""Company-owned, environment-bound credentials for the existing CGIBS client."""
import base64
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from .assisted_credentials import cipher
from .assisted_store import environment
from .core import DomainError, audit, company_row, now, pack

SCOPE = "assisted-ibs-profile"
SECRETS = ("client_id", "client_secret", "token_contrib")
URLS = ("registration_url", "download_template", "webhook_url")


def saved(conn, cid, env):
    result = conn.execute("SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?",
                          (cid, SCOPE, environment(env))).fetchone()
    return json.loads(result[0]) if result else None


def decrypt(db, conn, cid, env, data):
    try:
        raw = base64.b64decode(data["encrypted"], validate=True)
        aes = cipher(db, conn, cid, data["tax_id"], env, data["version"], raw[:12], False, purpose=SCOPE)
        return json.loads(aes.decrypt_and_verify(raw[28:], raw[12:28]))
    except (ValueError, TypeError, KeyError):
        raise DomainError("Credencial IBS indisponível. Confira o cofre da instalação.", 503) from None


def effective(db, conn, cid, env):
    from .assisted_ibs import profile
    data = saved(conn, cid, env)
    p = decrypt(db, conn, cid, env, data) if data else profile(cid, env)
    if company_row(conn, cid)["tax_id"] != p["tax_id"]:
        raise DomainError("Atualize o perfil IBS para o CNPJ desta empresa.", 409)
    return p


def public(db, conn, cid, env):
    data = saved(conn, cid, env)
    base = {"configured": False, "version": data["version"] if data else 0}
    root = os.environ.get("ESCRITURA_IBS_CREDENTIALS")
    if data and data["tax_id"] != company_row(conn, cid)["tax_id"]:
        return base
    if not data and not (root and (Path(root) / f"{cid}-{env}.json").is_file()):
        return base
    p = effective(db, conn, cid, env)
    return base | {k: p[k] for k in URLS} | {"configured": True, "external": not data}


def save(db, conn, cid, env, body, actor):
    data = saved(conn, cid, env)
    version = data["version"] if data else 0
    if type(body.get("version")) is not int or body["version"] != version:
        raise DomainError("Parâmetros IBS alterados. Reabra o cadastro.", 409)
    tax_id = company_row(conn, cid)["tax_id"]
    previous = effective(db, conn, cid, env) if public(db, conn, cid, env)["configured"] else {}
    p = {k: body.get(k) for k in URLS}
    for key in SECRETS:
        p[key] = body.get(key) or previous.get(key)
    if any(not isinstance(v, str) or not v.strip() or len(v) > 2048 for v in p.values()):
        raise DomainError("Preencha as credenciais e os endereços do ambiente IBS.")
    if len(p["token_contrib"]) < 24 or "{idArq}" not in p["download_template"]:
        raise DomainError("O token do webhook exige 24 caracteres e o download exige o marcador {idArq}.")
    for key in URLS:
        try:
            url = urlsplit(p[key])
            valid = url.scheme == "https" and url.hostname and not (url.username or url.password or url.fragment)
            if key == "webhook_url":
                valid = valid and not url.query and url.path == f"/integrations/v1/companies/{cid}/assisted/ibs/{env}"
            else:
                # Previously provisioned server routes stay usable. New destinations must be official.
                valid = valid and (p[key] == previous.get(key) or
                                   (url.hostname.endswith(".gov.br") and url.port in (None, 443)))
        except ValueError:
            valid = False
        if not valid:
            raise DomainError("Confira os endereços oficiais HTTPS e a rota do webhook desta empresa e ambiente.")
    p["tax_id"] = tax_id
    nonce = secrets.token_bytes(12)
    aes = cipher(db, conn, cid, tax_id, env, version + 1, nonce, True, purpose=SCOPE)
    encrypted, tag = aes.encrypt_and_digest(pack(p).encode())
    packed = pack({"tax_id": tax_id, "version": version + 1,
                   "encrypted": base64.b64encode(nonce + tag + encrypted).decode()})
    result = conn.execute("""INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,scope,key) DO UPDATE SET
        request_hash=excluded.request_hash, result_json=excluded.result_json, created_at=excluded.created_at
        WHERE operations.request_hash=?""", (cid, SCOPE, env, str(version+1), packed, now(), str(version)))
    if result.rowcount != 1:
        raise DomainError("Parâmetros IBS alterados. Reabra o cadastro.", 409)
    audit(conn, cid, actor, "configurar", SCOPE, env, {"version": version+1})
    return public(db, conn, cid, env)
