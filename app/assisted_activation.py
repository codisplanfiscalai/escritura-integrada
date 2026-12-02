"""Habilitação da CBS no cadastro da empresa, usando a agenda e o cofre existentes."""
import re

from .assisted_credentials import public, row, save, saved_profile, validate
from .assisted_store import environment
from .assisted_sync import token
from .core import DomainError, company_row
from .permissions import require


def prepare(db, conn, cid, env, uid, payload):
    require(conn, uid, cid, "system.companies", "edit")
    require(conn, uid, cid, "fiscal.assessments", "create")
    tax_id = company_row(conn, cid)["tax_id"]
    r = row(conn, cid, env)
    version = r["version"] if r else 0
    previous = saved_profile(db, conn, r, tax_id, env)
    profile = dict(previous) if previous else dict(consumer=tax_id, download_hosts=[], download_mode="receita")
    supplied = {key: payload[key] for key in ("client_id","client_secret") if key in payload}
    if supplied:
        if len(supplied) != 2 or any(not isinstance(v,str) or not v.strip() for v in supplied.values()):
            raise DomainError("Informe o Client ID e o Client Secret emitidos pela Receita.", 422)
        profile.update(supplied)
    if "consumer" in payload:
        if not isinstance(payload["consumer"], str):
            raise DomainError("Confira o CPF ou CNPJ do titular da credencial.", 422)
        profile["consumer"] = re.sub(r"[. /-]", "", payload["consumer"])
    scheduled = r["hours"] if r and previous else 0
    # A retry after a successful response was lost must keep the next scheduled run.
    if scheduled and profile == previous and payload["version"] in (version, version - 1):
        return None
    if payload["version"] != version:
        raise DomainError("Os parâmetros da empresa mudaram. Reabra a integração.", 409)
    if not profile.get("client_secret"):
        raise DomainError("Gere a credencial no portal da Receita e informe o Client ID e o Client Secret.", 422,
                          "cbs_credentials_required")
    if not isinstance(profile["consumer"],str) or not re.fullmatch(r"[0-9]{11}|[0-9]{14}", profile["consumer"]):
        raise DomainError("Confira o CPF ou CNPJ numérico do titular informado à Receita.", 422)
    try:
        profile = validate(profile, env)
    except (ValueError, KeyError, TypeError):
        raise DomainError("Confira a credencial e os ajustes da CBS para este ambiente.", 422) from None
    return tax_id, profile, scheduled or 24


def enable(db, cid, env, uid, actor, payload):
    environment(env)
    if type(payload.get("version")) is not int or set(payload) - {"version","client_id","client_secret","consumer"}:
        raise DomainError("Reabra a habilitação da CBS no cadastro da empresa.", 422)
    with db.read(snapshot=True) as conn:
        candidate = prepare(db, conn, cid, env, uid, payload)
        if candidate is None:
            return public(db, conn, cid, env)
    # Authenticate outside a transaction. Access tokens never go to the browser or vault.
    try:
        token(candidate[1])
    except DomainError as exc:
        if exc.code in ("remote_400", "remote_401", "remote_403"):
            raise DomainError("A Receita recusou a credencial. Confira o Client ID e o Client Secret.", 422,
                              "cbs_credentials_rejected") from None
        raise
    with db.transaction() as conn:
        current = prepare(db, conn, cid, env, uid, payload)
        if current is None:
            return public(db, conn, cid, env)
        if current != candidate:
            raise DomainError("O cadastro mudou durante a autenticação. Confira a empresa e tente novamente.", 409)
        _, profile, hours = current
        return save(db, conn, cid, env, profile | {"version":payload["version"],"interval":hours}, actor, uid)
