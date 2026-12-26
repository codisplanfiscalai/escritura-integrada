"""Seleção explícita por item. A base considerada é a declarada no grupo IBS/CBS."""

import json
from decimal import Decimal, ROUND_HALF_UP
from .core import DomainError, company_row, iso_date, now, pack
from .permissions import require

# Grupos que a fórmula nominal por base e alíquota consegue explicar integralmente.
REGULAR_XML_FIELDS = frozenset({
    "IBSCBS", "CST", "cClassTrib", "gIBSCBS", "vBC", "gIBSUF", "pIBSUF",
    "vIBSUF", "gIBSMun", "pIBSMun", "vIBSMun", "vIBS", "gCBS", "pCBS", "vCBS",
})

SCHEMA = """
CREATE TABLE IF NOT EXISTS intake_models(
 family TEXT NOT NULL, revision INTEGER NOT NULL, template_id INTEGER NOT NULL REFERENCES templates(id),
 start_date TEXT NOT NULL, model TEXT NOT NULL, PRIMARY KEY(family,revision));
CREATE TABLE IF NOT EXISTS intake_assignments(
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE, family TEXT NOT NULL,
 revision INTEGER NOT NULL, start_date TEXT NOT NULL, PRIMARY KEY(company_id,start_date),
 FOREIGN KEY(family,revision) REFERENCES intake_models(family,revision));
CREATE TABLE IF NOT EXISTS intake_evaluations(
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE, env TEXT NOT NULL, sha TEXT NOT NULL,
 created TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(company_id,env,sha));
CREATE TABLE IF NOT EXISTS intake_layouts(
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE, signature TEXT NOT NULL, version TEXT NOT NULL, delimiter TEXT NOT NULL, columns_json TEXT NOT NULL,
 PRIMARY KEY(company_id,signature,version));
"""


def save_model(conn, cid, uid, p):
    require(conn, uid, cid, "fiscal.parameters", "create", admin=True)
    template = conn.execute(
        "SELECT id FROM templates WHERE id=? AND source_company_id=?",
        (p.get("template_id"), cid),
    ).fetchone()
    family = str(p.get("family", "")).strip()
    start = iso_date(p.get("start_date"), "Vigência")
    model = p.get("model", "")
    if (
        not template
        or not 1 <= len(family) <= 80
        or model not in ("", "55", "65", "57", "62", "66", "NFSE")
    ):
        raise DomainError(
            "Selecione um modelo-base da empresa e uma espécie válida.", 422
        )
    n = conn.execute(
        "SELECT coalesce(max(revision),0)+1 FROM intake_models WHERE family=?",
        (family,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO intake_models VALUES(?,?,?,?,?)",
        (family, n, template[0], start, model),
    )
    return {"family": family, "revision": n}


def assign(conn, cid, uid, p):
    require(conn, uid, cid, "fiscal.parameters", "edit")
    start = iso_date(p.get("start_date"), "Vigência da adesão")
    model = conn.execute(
        "SELECT start_date FROM intake_models WHERE family=? AND revision=?",
        (p.get("family"), p.get("revision")),
    ).fetchone()
    if not model or model[0] > start:
        raise DomainError("Modelo inexistente ou fora da vigência.", 422)
    if conn.execute(
        "SELECT 1 FROM intake_assignments WHERE company_id=? AND start_date=?",
        (cid, start),
    ).fetchone():
        raise DomainError("Já existe uma adesão com esta vigência.", 409)
    conn.execute(
        "INSERT INTO intake_assignments VALUES(?,?,?,?)",
        (cid, p["family"], p["revision"], start),
    )
    return {"start_date": start}


def evaluate(conn, cid, env, sha, root, role):
    cached = conn.execute(
        "SELECT result FROM intake_evaluations WHERE company_id=? AND env=? AND sha=?",
        (cid, env, sha),
    ).fetchone()
    if cached:
        return json.loads(cached[0])
    company = company_row(conn, cid)
    info = root.find(".//{*}infNFe")
    if info is None:
        return None
    date = info.findtext("{*}ide/{*}dhEmi", "")[:10]
    model = info.findtext("{*}ide/{*}mod", "")
    template = conn.execute(
        """SELECT a.family,a.revision,m.model,t.rules_json FROM intake_assignments a
        JOIN intake_models m ON m.family=a.family AND m.revision=a.revision JOIN templates t ON t.id=m.template_id
        WHERE a.company_id=? AND a.start_date<=? ORDER BY a.start_date DESC LIMIT 1""",
        (cid, date),
    ).fetchone()
    rules = [
        ("empresa", dict(r))
        for r in conn.execute(
            "SELECT * FROM rules WHERE company_id=? AND valid_from<=? ORDER BY version DESC",
            (cid, date),
        )
    ]
    if template and template["model"] in ("", model):
        rules.extend(("modelo", r) for r in json.loads(template["rules_json"]))
    selected = []
    seen = set()
    for origin, r in rules:
        ident = (origin, r["family_id"])
        if ident in seen or r["valid_from"] > date:
            continue
        seen.add(ident)
        if (
            r["active"]
            and r["status"] == "validated"
            and (not r["valid_to"] or r["valid_to"] >= date)
        ):
            selected.append((origin, r))
    direction = "outgoing" if role == "emitido" else "incoming"
    result = []
    for item in info.findall("{*}det"):
        ncm = item.findtext("{*}prod/{*}NCM", "")
        cfop = item.findtext("{*}prod/{*}CFOP", "")
        base = item.findtext("{*}imposto/{*}IBSCBS/{*}gIBSCBS/{*}vBC")
        tax_group = item.find("{*}imposto/{*}IBSCBS")
        extra_fields = []
        if tax_group is not None:
            fields = {node.tag.rsplit("}", 1)[-1] for node in tax_group.iter()}
            extra_fields = sorted(fields - REGULAR_XML_FIELDS)
        used_flags = item.findall("{*}prod/{*}indBemMovelUsado")
        if used_flags and (len(used_flags) != 1 or used_flags[0].text != "1"):
            extra_fields = sorted(set(extra_fields) | {"indBemMovelUsado"})
        for tax in ("CBS", "IBS"):
            candidates = []
            for origin, r in selected:
                if r["tax"].upper() != tax or r["direction"] not in ("both", direction):
                    continue
                if any(
                    r.get(k) and r[k] != v
                    for k, v in (
                        ("ncm", ncm),
                        ("cfop", cfop),
                        ("regime", company["regime"]),
                        ("state", company["state"]),
                        ("municipality", company["ibge"]),
                    )
                ):
                    continue
                score = (
                    origin == "empresa",
                    sum(
                        bool(r.get(k))
                        for k in ("ncm", "cfop", "regime", "state", "municipality")
                    )
                    + int(r["direction"] != "both"),
                )
                candidates.append((score, origin, r))
            row = {"item": item.get("nItem"), "tax": tax, "base": base, "amount": None}
            if candidates:
                best = max(k for k, _, _ in candidates)
                hits = [(o, r) for k, o, r in candidates if k == best]
            else:
                hits = []
            if len(hits) == 1:
                origin, r = hits[0]
                row.update(
                    origin=origin,
                    rule=r["id"],
                    version=r["version"],
                    rate=r["rate"],
                    reason="Exceção da empresa"
                    if origin == "empresa"
                    else "Modelo global por vigência e especificidade",
                )
                if origin == "modelo":
                    row.update(family=template["family"], revision=template["revision"])
                if extra_fields:
                    row["reason"] += ". Revisar campos fora da fórmula regular: " + ", ".join(extra_fields)
                elif base is not None:
                    from .assisted_store import cents

                    row["amount"] = int(
                        (Decimal(cents(base)) * Decimal(r["rate"]) / 100).quantize(
                            Decimal("1"), rounding=ROUND_HALF_UP
                        )
                    )
            else:
                row["reason"] = "Regras concorrentes" if hits else "Sem regra aplicável"
            result.append(row)
    conn.execute(
        "INSERT INTO intake_evaluations VALUES(?,?,?,?,?)",
        (cid, env, sha, now(), pack(result)),
    )
    return result
