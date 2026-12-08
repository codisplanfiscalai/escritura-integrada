"""Control-plane compatibility is independent of a verified SVRS transport."""
import json
import time
from pathlib import Path

from jsonschema import Draft202012Validator

from .core import DomainError
from .permissions import require
from .reception_configuration import target_company

SCHEMAS = json.loads((Path(__file__).parent / "data/nfce_download_contracts.json").read_text())
VALIDATORS = {name: Draft202012Validator({"$defs": SCHEMAS, "$ref": "#/$defs/" + name}) for name in SCHEMAS}
DEFAULTS = dict(enabled=False, engine="auto", min_interval_seconds=5, max_attempts=5, max_pending_bytes=536870912)
# Populate only with engines reproduced under the authorized Windows identity.
VERIFIED_ENGINES = frozenset()


def validate(name, value):
    error = next(VALIDATORS[name].iter_errors(value), None)
    if error:
        raise DomainError("Parâmetros inválidos para a coleta NFC-e BA.", 422, "nfce_invalid_request")
    return value


def normalize(value, mode, uf):
    result = DEFAULTS | validate("NfcePolicy", value)
    if result["enabled"] and (mode != "local" or uf != "29"):
        raise DomainError("A coleta por chave exige modo local e estabelecimento da Bahia.", 422, "nfce_scope_mismatch")
    return result


def installation(conn, cid, est, ident):
    row = conn.execute("""SELECT c.user_id,c.revoked,c.expires,s.name,m.policy,m.version,r.report,r.seen
        FROM sync_installations s JOIN integration_credentials c ON c.id=s.credential
        LEFT JOIN monitor_settings m ON m.credential=s.credential
        LEFT JOIN monitor_runtime r ON r.credential=s.credential
        WHERE c.company_id=? AND s.credential=? AND s.tax_id=?""", (cid, ident, est)).fetchone()
    if not row:
        raise DomainError("Instalação indisponível neste estabelecimento.", 404, "nfce_scope_mismatch")
    policy = json.loads(row["policy"] or "{}")
    feature = DEFAULTS | policy.get("nfce_ba_svrs", {})
    runtime = json.loads(row["report"] or "{}")
    caps = runtime.get("capabilities", [])
    health = runtime.get("health", {})
    engine = next((eng for eng in ("http", "browser") if eng in VERIFIED_ENGINES
                   and feature["engine"] in ("auto", eng) and f"svrs_{eng}_v1" in caps), None)
    compatible = runtime.get("platform") == "windows" and "nfce_ba_svrs_v1" in caps
    active = not row["revoked"] and (row["expires"] == -1 or row["expires"] > time.time())
    uf = target_company(conn,cid,est)["state"]
    enabled = active and feature["enabled"] and policy.get("mode") == "local" and uf == "BA"
    reason = None
    if not active: reason = "Credencial revogada ou expirada."
    elif not enabled: reason = "Coleta desabilitada para este estabelecimento."
    elif not compatible: reason = "Aguardando Monitor Windows compatível."
    elif row["seen"] < time.time() - 900: reason = "Monitor sem comunicação recente."
    elif health.get("certificate") != "ready": reason = "Certificado indisponível na identidade do Monitor."
    elif engine == "browser" and (not health.get("interactive_session") or health.get("webview2_runtime") != "ready"):
        reason = "Aguardando sessão interativa com WebView2."
    elif health["pending_bytes"] >= feature["max_pending_bytes"] or health["free_disk_bytes"] < 8388608:
        reason = "Espaço local insuficiente para nova aquisição."
    elif not engine: reason = "Transporte SVRS pendente de validação com A1."
    return dict(id=ident, establishment=est, name=row["name"], enabled=enabled, compatible=compatible,
                reason=reason, seen=row["seen"], engine=engine, policy_version=row["version"] or 0,
                user_id=row["user_id"], runtime=runtime, policy=feature)


def authorize(conn, cid, est, ident, *, acquire=False):
    config = installation(conn, cid, est, ident)
    require(conn, config["user_id"], cid, "fiscal.imports", "import")
    if not config["enabled"] or not config["compatible"] or (acquire and config["reason"]):
        code = "nfce_capability_disabled" if not config["enabled"] else "nfce_monitor_incompatible"
        raise DomainError(config["reason"], 409, code)
    return config
