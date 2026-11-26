"""Evidências da apuração, segregadas por empresa, ambiente e origem."""

import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from .cbs_returns import normalize_return
from .core import DomainError, company_row, digest, now, pack, period
from .importers import _xml_tree

PILOT = "piloto-producao-restrita"
BETA = "beta-producao"

DDL = """
CREATE TABLE IF NOT EXISTS rtc_files (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
 env TEXT NOT NULL, kind TEXT NOT NULL, hash TEXT NOT NULL, origin TEXT NOT NULL,
 acquired TEXT NOT NULL, raw BLOB NOT NULL, ticket TEXT NOT NULL, actor TEXT NOT NULL,
 UNIQUE(company_id,env,kind,hash,origin));
CREATE TABLE IF NOT EXISTS rtc_rows (
 file_id INTEGER NOT NULL REFERENCES rtc_files(id) ON DELETE CASCADE, period TEXT NOT NULL,
 doc TEXT NOT NULL, role TEXT NOT NULL, identity TEXT NOT NULL, changed TEXT NOT NULL,
 fingerprint TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(file_id,identity,changed,fingerprint));
CREATE INDEX IF NOT EXISTS rtc_period ON rtc_rows(period,file_id,doc);
CREATE TABLE IF NOT EXISTS rtc_receipts (
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE, receipt TEXT NOT NULL,
 issues INTEGER NOT NULL, PRIMARY KEY(company_id,receipt));
CREATE TABLE IF NOT EXISTS rtc_profiles (
 company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE, env TEXT NOT NULL,
 base TEXT NOT NULL,version INTEGER NOT NULL,secret BLOB NOT NULL,hours INTEGER NOT NULL,
 uid INTEGER NOT NULL REFERENCES users(id),next_run REAL NOT NULL,PRIMARY KEY(company_id,env));
CREATE TABLE IF NOT EXISTS rtc_requests (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
 base TEXT NOT NULL, env TEXT NOT NULL, kind TEXT NOT NULL, consumer TEXT NOT NULL, credential TEXT NOT NULL,
 created TEXT NOT NULL, state TEXT NOT NULL, ticket TEXT, next_try REAL NOT NULL, detail TEXT NOT NULL,
 actor TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS rtc_quota ON rtc_requests(credential,kind,created);
"""


def environment(value):
    if value not in (PILOT, BETA):
        raise DomainError("Selecione o ambiente de apuração.")
    return value


def cents(value):
    try:
        number = Decimal(str(value)) * 100
        if (
            not number.is_finite()
            or abs(number) > 10**17
            or number != number.to_integral_value()
        ):
            raise ValueError()
        return int(number)
    except (InvalidOperation, TypeError, ValueError):
        raise DomainError("Valor monetário inválido no arquivo.") from None


def record(conn, cid, env, kind, raw, origin, actor, ticket, rows):
    sha = digest(raw)
    conn.execute(
        """INSERT INTO rtc_files(company_id,env,kind,hash,origin,acquired,raw,ticket,actor)
                    VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
        (cid, env, kind, sha, origin, now(), raw, ticket, actor),
    )
    fid = conn.execute(
        "SELECT id FROM rtc_files WHERE company_id=? AND env=? AND kind=? AND hash=? AND origin=?",
        (cid, env, kind, sha, origin),
    ).fetchone()[0]
    conn.executemany(
        "INSERT INTO rtc_rows VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
        (
            (fid, pa, key, role, identity, changed, digest(values), pack(values))
            for pa, key, role, identity, changed, values in rows
        ),
    )
    return fid


def cbs_file(conn, cid, env, kind, raw, actor, ticket, consumer, origin):
    base = company_row(conn, cid)["tax_id"][:8]
    if kind in ("pagamento", "recolhimento"):
        return payment_file(
            conn, cid, env, kind, raw, actor, ticket, consumer, origin, base
        )
    result = normalize_return(
        raw,
        dict(
            environment=environment(env),
            query=kind,
            ni=base,
            niConsumidor=consumer,
            ticket=ticket,
            version="1.3",
            schema_version="1.0.0",
            observed_at=now(),
        ),
    )
    if result["status"] != "valid":
        raise DomainError(
            "Retorno CBS incompatível com o leiaute, titular ou tíquete informado.", 422
        )
    rows = []
    for position in result["positions"]:
        s = position["scope"]
        month, year = s["pa"].split("/")
        pa = period(year + "-" + month)
        values = {k: cents(v["value"]) for k, v in position["monetary"].items()}
        changed = (
            datetime.fromisoformat(position["atualizacao"])
            .astimezone(timezone.utc)
            .isoformat(timespec="microseconds")
        )
        rows.append(
            (
                pa,
                s["chave"],
                kind,
                pack([s["origem"], s["documento"], s["chave"]]),
                changed,
                values,
            )
        )
    return record(conn, cid, env, kind, raw, origin, actor, ticket, rows)


def payment_file(conn, cid, env, kind, raw, actor, ticket, consumer, origin, base):
    from pathlib import Path
    from jsonschema import Draft202012Validator, ValidationError
    from .cbs_returns import _pairs

    try:
        content = json.loads(raw, parse_float=Decimal, object_pairs_hook=_pairs)
        schema_path = (
            Path(__file__).parent / "cbs_reference" / (kind + "-retorno.schema.json")
        )
        schema = json.loads(schema_path.read_bytes(), parse_float=Decimal)
        Draft202012Validator(schema).validate(content)
        if (content["ni"], content["niConsumidor"], content["tiqueteSolicitacao"]) != (
            base,
            consumer,
            ticket,
        ):
            raise ValueError()
        timestamp = datetime.fromisoformat(content["geradoEm"])
        if timestamp.tzinfo is None:
            raise ValueError()
        changed = timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
        rows = []
        for group in content["apuracao"]:
            for payment in group["pagamentos"]:
                for line in payment["composicao"]:
                    month, year = line["pa"].split("/")
                    identity = pack([payment["numeroDARF"], line["sequencial"]])
                    doc = line.get("chaveDFE") or "DARF " + payment["numeroDARF"]
                    values = {
                        f: cents(line[f])
                        for f in ("principal", "multa", "juros", "total")
                    }
                    values.update(
                        darf=payment["numeroDARF"], arrecadacao=group["dataArrecadacao"]
                    )
                    rows.append(
                        (
                            period(year + "-" + month),
                            doc,
                            kind,
                            identity,
                            changed,
                            values,
                        )
                    )
        return record(
            conn, cid, environment(env), kind, raw, origin, actor, ticket, rows
        )
    except (KeyError, ValidationError, ValueError, TypeError, RecursionError):
        raise DomainError(
            "Arquivo de arrecadação incompatível com o contrato ou o titular.", 422
        ) from None


IBS_FIELDS = (
    "CREDITO_A_PROPRIAR",
    "CREDITO_NAO_UTILIZADO",
    "CREDITO_UTILIZADO",
    "DEBITO_EM_ABERTO",
    "DEBITO_EXTINTO",
    "RECURSO_FINANCEIRO_DISPONIVEL_PARA_TRANSFERENCIA",
    "RECURSO_FINANCEIRO_A_TRANSFERIR",
)


def ibs_file(conn, cid, env, raw, actor, origin="arquivo"):
    target = company_row(conn, cid)["tax_id"]
    try:
        header = json.loads(raw, parse_float=Decimal)["header"]
        ops = header["operacoes"]
        if (
            not isinstance(ops, list)
            or len(ops) != header["parametrosgeracao"]["qtdoperacoes"]
        ):
            raise ValueError()
        rows = []
        for op in ops:
            key = op["CHAVE_ACESSO"]
            supplier, buyer = op["CNPJ_FORNECEDOR"], op["CNPJ_ADQUIRENTE"]
            if (
                not isinstance(key, str)
                or not key
                or not {target, target[:8]}.intersection((supplier, buyer))
            ):
                raise ValueError()
            for movement in op.get("extrato_cc", {}).get("lista", []):
                pa = period(movement["DTH_LANCTO"][:7])
                values = {f: cents(movement[f]) for f in IBS_FIELDS}
                values.update(mov=movement["MOV"], date=movement["DTH_LANCTO"])
                identity = pack([op["ID"], movement["ID"]])
                rows.append((pa, key, "ibs", identity, "", values))
        return record(
            conn,
            cid,
            environment(env),
            "ibs",
            raw,
            origin,
            actor,
            header["nomearquivo"],
            rows,
        )
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        raise DomainError(
            "Extrato IBS incompatível com o MOC ou com a empresa ativa.", 422
        ) from None


CTE_NS = "{http://www.portalfiscal.inf.br/cte}"
CTE_CANCEL_TAG = CTE_NS+"procEventoCTe"


def cte_field(root, path):
    return root.findtext("/".join(CTE_NS+name for name in path.split("/")), default="").strip()


def cte_cancellation(root, expected):
    request, result = "eventoCTe/infEvento/", "retEventoCTe/infEvento/"
    key = cte_field(root,result+"chCTe")
    protocol = cte_field(root,result+"nProt")
    authorization = cte_field(root,request+"detEvento/evCancCTe/nProt")
    if (not re.fullmatch("[A-Z0-9]{44}",key) or key[20:22] != "57"
            or not re.fullmatch("[0-9]{15,17}",protocol)
            or not re.fullmatch("[0-9]{15,17}",authorization)
            or cte_field(root,result+"cStat") != "135"):
        raise ValueError("Evento de cancelamento do CT-e sem registro vinculado.")
    for field,value in (("tpAmb",expected),("tpEvento","110111"),("chCTe",key),("nSeqEvento","1")):
        if any(cte_field(root,path+field)!=value for path in (request,result)):
            raise ValueError("Dados do evento ou do retorno do CT-e divergem.")
    if cte_field(root,request+"CNPJ") != key[6:20]:
        raise ValueError("Autor do evento diverge do emitente do CT-e.")
    return key,authorization,protocol,period(cte_field(root,result+"dhRegEvento")[:7])


def cte_cancellation_link(conn, cid, env, key, authorization, target):
    rows = conn.execute(
        """SELECT f.raw FROM rtc_files f JOIN rtc_rows r ON f.id=r.file_id
           WHERE f.company_id=? AND f.env=? AND r.doc=? AND r.role IN ('emitido','recebido')""",
        (cid,env,key),
    )
    for row in rows:
        root = _xml_tree(bytes(row["raw"]))
        if root.tag != CTE_NS+"cteProc":
            continue
        identities = {cte_field(root,"CTe/infCte/"+tag+"/CNPJ")
                      for tag in ("emit","dest","toma4","ide/toma4","rem","receb","exped")}
        if target in identities and cte_field(root,"protCTe/infProt/nProt")==authorization:
            return True
    return False


def xml_file(conn, cid, env, raw, actor, origin, receipt="", *, establishment=None, linked_key=None):
    """Totais documentais do grupo regular. A recepção do arquivo não confere crédito."""
    root = _xml_tree(raw)
    ns, _, tag = root.tag.rpartition("}")
    ns += "}"

    def field(node, path):
        return node.findtext(
            "/".join(ns + x for x in path.split("/")), default=""
        ).strip()

    def optional(path):
        value = field(root, path)
        return cents(value) if value else None

    target = company_row(conn, cid)["tax_id"]
    if establishment:
        from .service_register import establishments
        if establishment not in establishments(conn, cid):
            raise ValueError("Estabelecimento não autorizado.")
        target = establishment
    expected = "1" if environment(env) == BETA else "2"
    layouts = {
        "nfeProc": ("nfe", "NFe", "protNFe", "infNFe"),
        "cteProc": ("cte", "CTe", "protCTe", "infCte"),
        "nf3eProc": ("nf3e", "NF3e", "protNF3e", "infNF3e"),
        "nfcomProc": ("nfcom", "NFCom", "protNFCom", "infNFCom"),
    }
    if tag in layouts:
        schema, doc, prot, info = layouts[tag]
        if ns != "{http://www.portalfiscal.inf.br/" + schema + "}":
            raise ValueError()
        prefix = doc + "/" + info + "/"
        key = field(root, prot + "/infProt/ch" + doc)
        node = root.find(ns + doc + "/" + ns + info)
        if (
            not re.fullmatch("[A-Z0-9]{44}", key)
            or node is None
            or node.get("Id") != doc + key
        ):
            raise ValueError()
        if (
            field(root, prefix + "ide/tpAmb") != expected
            or field(root, prot + "/infProt/tpAmb") != expected
        ):
            raise ValueError()
        if field(root, prot + "/infProt/cStat") not in ("100", "150") or not field(
            root, prot + "/infProt/nProt"
        ):
            raise ValueError()
        pa = period(field(root, prefix + "ide/dhEmi")[:7])
        issuer = field(root, prefix + "emit/CNPJ")
        recipients = [
            field(root, prefix + x + "/CNPJ")
            for x in ("dest", "toma4", "ide/toma4", "rem", "receb", "exped")
        ]
        if target != issuer and target not in recipients:
            raise ValueError()
        totals = prefix + "total/IBSCBSTot/"
        values = dict(
            model=field(root, prefix + "ide/mod"),
            number=field(root, prefix + "ide/n" + doc.replace("NFe", "NF")),
            cbs=optional(totals + "gCBS/vCBS"),
            ibs=optional(totals + "gIBS/vIBS"),
        )
        direction = "emitido" if issuer == target else "recebido"
    elif tag == "NFSe" and ns == "{http://www.sped.fazenda.gov.br/nfse}":
        from .reception_metadata import classify

        meta = classify(raw, "nfse_adn", target)
        node = root.find(ns + "infNFSe")
        key = node.get("Id", "").removeprefix("NFS") if node is not None else ""
        if (
            not re.fullmatch("[0-9A-Z]{50}",key)
            or len({"issuer","recipient"} & set(meta["company_roles"]))!=1
            or field(root, "infNFSe/DPS/infDPS/tpAmb") != expected
        ):
            raise ValueError()
        pa = period(meta["declared_competence"][:7])
        direction = "emitido" if "issuer" in meta["company_roles"] else "recebido"
        values = dict(
            model="NFS-e",
            number=meta["number"],
            cbs=optional("infNFSe/IBSCBS/totCIBS/gCBS/vCBS"),
            ibs=optional("infNFSe/IBSCBS/totCIBS/gIBS/vIBSTot"),
        )
    elif root.tag == CTE_CANCEL_TAG:
        key, authorization, protocol, pa = cte_cancellation(root,expected)
        if not cte_cancellation_link(conn,cid,env,key,authorization,target):
            raise ValueError("O cancelamento aguarda o CT-e autorizado no estabelecimento.")
        direction = "cancelamento"
        values = {"protocol":protocol,"authorization":authorization,"model":"57"}
    elif tag == "procEventoNFe" and ns == "{http://www.portalfiscal.inf.br/nfe}":
        event = "retEvento/infEvento/"
        key = field(root, event + "chNFe")
        if (
            field(root, event + "tpAmb") != expected
            or field(root, event + "tpEvento") not in ("110111", "110112")
            or field(root, event + "cStat") != "135"
            or not re.fullmatch("[A-Z0-9]{44}", key)
        ):
            raise ValueError()
        if (
            origin not in ("recepção",)
            and target != key[6:20]
            and linked_key != key
            and not conn.execute(
                "SELECT 1 FROM rtc_rows r JOIN rtc_files f ON f.id=r.file_id WHERE f.company_id=? AND f.env=? AND r.doc=?",
                (cid, env, key),
            ).fetchone()
        ):
            raise ValueError()
        pa = period(field(root, event + "dhRegEvento")[:7])
        direction = "cancelamento"
        values = {"protocol": field(root, event + "nProt")}
    else:
        raise ValueError()
    return record(
        conn,
        cid,
        env,
        "xml",
        raw,
        origin,
        actor,
        receipt,
        [(pa, key, direction, key, "", values)],
    )
