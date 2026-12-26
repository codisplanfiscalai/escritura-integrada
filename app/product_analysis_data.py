"""Company-scoped evidence, product aliases and inventory observations."""

import calendar
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .core import (
    DomainError,
    audit,
    company_row,
    digest,
    ensure_open,
    iso_date,
    now,
    pack,
    period,
    text,
)
from .cfop import reference_index
from .fiscal_analytics import _allocate
from .service_register import classified_sources

SCOPE = "product-analysis-v1"
ZERO = Decimal(0)
ONE = Decimal(1)
EVENTS = {
    "purchase",
    "sale",
    "purchase_return",
    "sale_return",
    "transfer_in",
    "transfer_out",
    "loss",
    "other_in",
    "other_out",
    "ignore",
}
RATES = ("tax_rate", "expense_rate", "purchase_credit", "service_cost")


def number(value, label, maximum="9999999999999", positive=False):
    try:
        if isinstance(value, bool) or not re.fullmatch(r"\d{1,13}(\.\d{1,8})?", str(value)):
            raise ValueError()
        n = Decimal(str(value))
        if n > Decimal(maximum) or (positive and not n):
            raise ValueError()
        return n
    except (ValueError, InvalidOperation):
        raise DomainError(
            f"{label}: informe um número válido, com até oito casas decimais."
        ) from None


def cents(n):
    return None if n is None else int((n * 100).quantize(ONE, rounding=ROUND_HALF_UP))


def month_end(value):
    value = period(value)
    y, m = map(int, value.split("-"))
    return f"{value}-{calendar.monthrange(y,m)[1]:02}"


def records(conn, cid):
    return {
        r["key"]: json.loads(r["result_json"])
        for r in conn.execute(
            "SELECT key,result_json FROM operations WHERE company_id=? AND scope=?", (cid, SCOPE)
        )
    }


def masters(conn, cid):
    return {
        r["id"]: dict(r) | {"data": json.loads(r["data_json"])}
        for r in conn.execute(
            "SELECT id,code,name,active,kind,tax_id,data_json FROM masters WHERE company_id=? AND kind IN ('product','service','establishment')",
            (cid,),
        )
    }


def save_record(conn, cid, kind, payload, actor):
    """Compare-and-swap also covers concurrent first inserts in PostgreSQL."""
    if not isinstance(payload, dict):
        raise DomainError("Informe os dados da operação.")
    catalog = masters(conn, cid)

    def master(n, kinds):
        if type(n) is not int or n not in catalog or catalog[n]["kind"] not in kinds:
            raise DomainError("Cadastro incompatível com a empresa ativa.")
        return catalog[n]

    if kind == "alias":
        src = text(payload.get("origin"), "Origem", True, 64)
        if not re.fullmatch("[a-f0-9]{64}", src):
            raise DomainError("Origem de item inválida.")
        m = master(payload.get("master_id"), {"product", "service"})
        rules = records(conn, cid)
        _, _, known, _ = source_rows(conn, cid, "9999-12-31", None, rules, catalog)
        origin = known.get(src)
        if not origin or origin["kind"] != m["kind"]:
            raise DomainError("Confira o item de origem e o tipo do cadastro de destino.")
        if not m["active"]:
            raise DomainError("Selecione um cadastro ativo.")
        if not m["data"].get("unit") and m["kind"] == "product":
            raise DomainError("Informe primeiro a unidade de estoque no cadastro de destino.")
        value = {
            "origin": src,
            "master_id": m["id"],
            "factor": str(number(payload.get("factor"), "Fator de conversão", positive=True)),
        }
        key = "alias:" + src
    elif kind == "operation":
        code = text(payload.get("cfop"), "CFOP", True, 4)
        event = payload.get("event")
        if not re.fullmatch(r"[123567]\d{3}", code) or event not in EVENTS:
            raise DomainError("CFOP ou natureza de movimento inválidos.")
        incoming = code[0] in "123"
        if (
            event != "ignore"
            and (event in {"purchase", "sale_return", "transfer_in", "other_in"}) != incoming
        ):
            raise DomainError("Natureza incompatível com a direção do CFOP.")
        start = period(payload.get("from") or "1900-01")
        value = {"cfop": code, "event": event, "from": start}
        key = f"operation:{code}:{start}"
    elif kind == "transfer":
        did = payload.get("document_id")
        pos = payload.get("position")
        st = payload.get("store")
        day = iso_date(payload.get("date"))
        if type(did) is not int or type(pos) is not int or pos < 1 or type(st) is not int or st < 0:
            raise DomainError("Origem ou destino da transferência inválidos.")
        if st:
            master(st, {"establishment"})
        doc = conn.execute(
            "SELECT id,posting_date,version,items_json,cfop,direction,status,extra_json FROM documents WHERE company_id=? AND id=?",
            (cid, did),
        ).fetchone()
        if (
            not doc
            or doc["version"] != payload.get("document_version")
            or doc["status"] != "booked"
        ):
            raise DomainError("Documento alterado. Confira a escrituração.", 409)
        items = json.loads(doc["items_json"])
        extra = json.loads(doc["extra_json"])
        if (
            pos > len(items)
            or doc["direction"] != "outgoing"
            or classify(
                items[pos - 1].get("cfop") or doc["cfop"],
                doc["posting_date"],
                doc["direction"],
                records(conn, cid),
            )
            != "transfer_out"
        ):
            raise DomainError("Selecione uma saída por transferência.")
        if extra.get("book_cancellation") or day < doc["posting_date"]:
            raise DomainError("Confira a data e a situação da transferência.")
        from_store = extra.get("establishment_id") or next(
            (
                n
                for n, m in catalog.items()
                if m["kind"] == "establishment"
                and m["tax_id"] == (extra.get("issuer") or {}).get("tax_id")
            ),
            0,
        )
        if st == from_store:
            raise DomainError("Origem e destino devem ser estabelecimentos distintos.")
        recipient = (extra.get("recipient") or {}).get("tax_id")
        dest_tax = catalog[st]["tax_id"] if st else company_row(conn, cid)["tax_id"]
        if recipient and recipient != dest_tax:
            raise DomainError("O destinatário do documento difere do estabelecimento selecionado.")
        ensure_open(conn, cid, day[:7], "fiscal")
        value = dict(
            document_id=did, position=pos, document_version=doc["version"], store=st, date=day
        )
        key = f"transfer:{did}:{pos}"
    elif kind == "evidence":
        did = payload.get("document_id")
        pos = payload.get("position")
        if type(did) is not int or type(pos) is not int or pos < 1:
            raise DomainError("Item fiscal inválido.")
        doc = conn.execute(
            "SELECT items_json,model,version,posting_date FROM documents WHERE company_id=? AND id=?",
            (cid, did),
        ).fetchone()
        if not doc or pos > max(len(json.loads(doc["items_json"])), int(doc["model"] == "NFSE")):
            raise DomainError("Item não encontrado nesta empresa.", 404)
        if payload.get("document_version") != doc["version"]:
            raise DomainError("O documento foi alterado. Reabra o item.", 409)
        value = {"document_id": did, "position": pos, "document_version": doc["version"]}
        for field in ("credit", "tax", "expense", "return_cost"):
            raw = payload.get(field)
            value[field] = None if raw in ("", None) else str(number(raw, field))
        if not any(
            value[k] is not None for k in ("credit", "tax", "expense", "return_cost")
        ) and not payload.get("version"):
            raise DomainError("Informe ao menos um valor comprovado.")
        key = f"evidence:{did}:{pos}"
    elif kind == "pricing":
        start = period(payload.get("from"))
        mid = payload.get("master_id", 0)
        if type(mid) is not int or mid < 0:
            raise DomainError("Produto inválido.")
        if mid:
            master(mid, {"product", "service"})
        value = {"from": start, "master_id": mid}
        for field, choices in {
            "regime": ("regular", "das", "simples_regular"),
            "basis": ("operation", "total"),
            "commission_basis": ("operation", "total"),
        }.items():
            if payload.get(field) not in (None, ""):
                if payload[field] not in choices:
                    raise DomainError("Premissa de precificação inválida.")
                value[field] = payload[field]
        for field in (
            "inside",
            "ibs",
            "cbs",
            "taxable",
            "expense",
            "commission",
            "buyer_credit",
            "margin_pct",
        ):
            raw = payload.get(field)
            if raw not in (None, ""):
                value[field] = str(number(raw, field, "100"))
        if payload.get("fixed_expense") not in (None, ""):
            value["fixed_expense"] = str(number(payload["fixed_expense"], "Despesa fixa por unidade"))
        if value.get("regime") == "das" and any(Decimal(value.get(k, "0")) for k in ("ibs", "cbs")):
            raise DomainError("No cenário integral no DAS, IBS e CBS por fora devem ser zero.")
        key = f"pricing:{mid}:{start}"
    elif kind == "policy":
        start = period(payload.get("from"))
        mid = payload.get("master_id", 0)
        if mid:
            master(mid, {"product", "service"})
        value = {"from": start, "master_id": mid}
        for field in RATES:
            raw = payload.get(field)
            value[field] = (
                None
                if raw in (None, "")
                else str(number(raw, field, "100" if field != "service_cost" else "9999999999999"))
            )
        key = f"policy:{mid}:{start}"
    elif kind in {"opening", "count", "adjust", "coverage"}:
        day = iso_date(payload.get("date"))
        store = payload.get("store", 0)
        if type(store) is not int or store < 0:
            raise DomainError("Estabelecimento inválido.")
        if store:
            master(store, {"establishment"})
        value = {"date": day, "store": store}
        key = f"{kind}:{store}:{day}"
        if kind != "coverage":
            mid = master(payload.get("master_id"), {"product"})["id"]
            q = number(payload.get("quantity"), "Quantidade")
            value.update(master_id=mid, quantity=str(q))
            key += f":{mid}"
            if kind == "count" and f"adjust:{store}:{day}:{mid}" in records(conn, cid):
                raise DomainError(
                    "Esta contagem já originou um ajuste. Registre a correção em novo corte.", 409
                )
            if kind in {"opening", "adjust"}:
                cost = number(payload.get("unit_cost"), "Custo unitário")
                value["unit_cost"] = str(cost)
                if kind == "adjust":
                    count = records(conn, cid).get(f"count:{store}:{day}:{mid}")
                    if not count or Decimal(count["quantity"]) != q:
                        raise DomainError(
                            "Registre a contagem desta data antes de aprovar o ajuste."
                        )
                ensure_open(conn, cid, day[:7], "fiscal")
        else:
            value["from"] = iso_date(payload.get("from"))
            if value["from"] > day:
                raise DomainError("Intervalo de cobertura invertido.")
    else:
        raise DomainError("Tipo de operação inválido.")
    value.update(
        kind=kind,
        reason=text(payload.get("reason"), "Fonte ou justificativa", True, 500),
        actor=actor,
        updated_at=now(),
    )
    version = payload.get("version", 0)
    if type(version) is not int or version < 0:
        raise DomainError("Versão inválida.")
    value["version"] = version + 1
    if version:
        cur = conn.execute(
            "UPDATE operations SET request_hash=?,result_json=? WHERE company_id=? AND scope=? AND key=? AND request_hash=?",
            (str(version + 1), pack(value), cid, SCOPE, key, str(version)),
        )
    else:
        cur = conn.execute(
            "INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            (cid, SCOPE, key, "1", pack(value), now()),
        )
    if cur.rowcount != 1:
        raise DomainError(
            "O registro já foi alterado. Atualize antes de salvar.", 409, "stale_version"
        )
    audit(conn, cid, actor, "edit", "product-analysis", key, value)
    return value


def cfop_rules(settings):
    grouped = {}
    for entry in settings.values():
        if entry.get("kind") == "operation":
            grouped.setdefault(entry["cfop"], []).append(entry)
    return {
        code: sorted(rules, key=lambda r: r["from"], reverse=True)
        for code, rules in grouped.items()
    }


def classify(code, day, direction, settings):
    if not code or code[0] not in ("123" if direction == "incoming" else "567"):
        return "pending"
    rules = (
        settings["_cfop"].get(code, [])
        if "_cfop" in settings
        else cfop_rules(settings).get(code, [])
    )
    for rule in rules:
        if rule["from"] <= day[:7]:
            return rule["event"]
    rows = [
        r
        for r in reference_index().get(code, [])
        if r["wording_valid_from"] <= day
        and (not r["wording_valid_to"] or day <= r["wording_valid_to"])
    ]
    if len(rows) != 1:
        return "pending"
    title = rows[0]["title"].lower()
    if any(
        x in title
        for x in (
            "simples faturamento",
            "venda à ordem",
            "por conta e ordem",
            "entrega futura",
            "não deva por ele transitar",
            "não transit",
            "ativo imobilizado",
            "uso ou consumo",
            "industrialização efetuada",
        )
    ):
        return "pending"
    if code in {"1910", "2910", "5910", "6910"} and "bonificação" in title:
        return "other_in" if direction == "incoming" else "other_out"
    if title.startswith("devolução de compra"):
        return "purchase_return"
    if title.startswith("devolução de venda"):
        return "sale_return"
    if title.startswith("compra") and direction == "incoming":
        return "purchase"
    if title.startswith("venda") and direction == "outgoing":
        return "sale"
    if title.startswith("transferência") and any(
        x in title for x in ("mercadoria", "produção", "industrialização", "comercialização")
    ):
        return "transfer_in" if direction == "incoming" else "transfer_out"
    if "perda, roubo ou deterioração" in title:
        return "loss"
    return "pending"


def decimal_field(v):
    if v in (None, ""):
        return ZERO
    n = Decimal(str(v).replace(",", "."))
    if not n.is_finite():
        raise ValueError()
    return n


def item_amounts(items, total):
    """Use declared item adjustments, distributing only the remaining header difference."""
    amounts = []
    weights = []
    for i in items:
        fields = i.get("declared_product_fields") or {}
        raw = i.get("raw_fields") or {}
        tax = i.get("taxes") or {}
        value = decimal_field(i.get("total"))
        if fields.get("indTot") == "0":
            amounts.append(ZERO)
            weights.append(ZERO)
            continue
        weights.append(max(ZERO, value))
        value -= decimal_field(fields.get("vDesc", raw.get("VL_DESC")))
        for k in ("vFrete", "vSeg", "vOutro"):
            value += decimal_field(fields.get(k))
        for k in ("vIPI", "vICMSST", "vFCPST", "vII", "vIPIDevol"):
            value += sum(
                (
                    decimal_field(v)
                    for key, v in tax.items()
                    if key.replace(".", "/").split("/")[-1] == k
                ),
                ZERO,
            )
        amounts.append(value)
    delta = total - sum(amounts, ZERO)
    if delta and sum(weights) > 0:
        return [v + a for v, a in zip(amounts, _allocate(delta, weights))], True
    if delta:
        raise ValueError("Valor de cabeçalho sem base para rateio")
    return amounts, False


def commercial_gtin(value):
    code = str(value or "").strip()
    if len(code) not in (8, 12, 13, 14) or not re.fullmatch(r"[0-9]+", code) or len(set(code)) == 1:
        return None
    digits = sum(int(x) * (3 if i % 2 == 0 else 1) for i, x in enumerate(reversed(code[:-1])))
    return code.zfill(14) if (digits + int(code[-1])) % 10 == 0 else None


def source_rows(conn, cid, end, store_filter, rules, catalog, start="0001-01-01"):
    rules = rules | {"_cfop": cfop_rules(rules)}
    company = company_row(conn, cid)
    result = []
    issues = []
    origins = {}
    stores = {0: company["name"]}
    stores.update({n: m["name"] for n, m in catalog.items() if m["kind"] == "establishment"})
    tax_stores = {
        m["tax_id"]: n for n, m in catalog.items() if m["kind"] == "establishment" and m["tax_id"]
    }
    own_issuers = set(tax_stores) | {company["tax_id"]}
    by_gtin = {}
    protected = {r.get("master_id") for r in rules.values() if isinstance(r, dict)}
    for m in catalog.values():
        data = m["data"]
        identity = data.get("import_identity") or {}
        gtin = commercial_gtin(data.get("barcode"))
        unit = str(data.get("unit") or "").strip().upper()
        if (
            m["kind"] != "product"
            or not m["active"]
            or not gtin
            or not unit
            or identity
            and identity.get("issuer") not in own_issuers
        ):
            continue
        key = gtin, unit
        by_gtin[key] = None if key in by_gtin else m
    cancelled = {
        r[0]
        for r in conn.execute(
            """SELECT DISTINCT r.doc FROM rtc_rows r JOIN rtc_files f ON f.id=r.file_id
        WHERE f.company_id=? AND f.env=? AND r.role='cancelamento'""",
            (cid, "beta-producao"),
        )
    }
    review_keys = set()
    for entry in classified_sources(conn, cid).values():
        if entry.get("environment") != "1":
            continue
        if entry["kind"] == "event":
            key = entry.get("access_key")
            if not entry.get("problem") and entry.get("event_kind") in ("cancelled", "substituted"):
                cancelled.add(key)
            elif key:
                review_keys.add(key)
        elif not entry.get("problem") and entry.get("service", {}).get("substituted_key"):
            cancelled.add(entry["service"]["substituted_key"])
    internal_codes = {(m["kind"], m["code"]): m for m in catalog.values() if m["active"]}
    # extra_json can include the entire XML and its book. Read only the fields used here.
    from .sql_support import dialect

    fields = (
        "issuer",
        "recipient",
        "establishment_id",
        "book_cancellation",
        "document_state",
        "environment",
        "service_bookkeeping",
    )
    extra = dialect(
        conn,
        "json_object("
        + ",".join("'" + f + "',json_extract(extra_json,'$." + f + "')" for f in fields)
        + ")",
        "jsonb_build_object("
        + ",".join("'" + f + "',extra_json::jsonb -> '" + f + "'" for f in fields)
        + ")::text",
    )
    docs = conn.execute(
        f"""SELECT id,number,series,model,direction,partner_name,partner_tax_id,posting_date,key,
        total_cents,items_json,{extra} AS extra_json,status,cfop,version FROM documents WHERE company_id=? AND period BETWEEN ? AND ? AND posting_date BETWEEN ? AND ?
        AND model IN ('55','65','01','1B','04','NFSE') ORDER BY posting_date,id""",
        (cid, start[:7], end[:7], start, end),
    )
    for doc in docs:
        extra = json.loads(doc["extra_json"])
        day = doc["posting_date"]
        side = doc["direction"]
        own = extra.get("recipient" if side == "incoming" else "issuer") or {}
        st = extra.get("establishment_id") or tax_stores.get(own.get("tax_id"), 0)
        if store_filter is not None and store_filter != st:
            continue
        if (
            extra.get("book_cancellation")
            or extra.get("document_state") == "cancelled"
            or extra.get("environment") in ("2", 2)
        ):
            continue
        if doc["key"] and doc["key"] in cancelled:
            continue

        def issue(why, sku=None):
            issues.append(
                dict(
                    date=day,
                    document_id=doc["id"],
                    document=doc["number"],
                    store=st,
                    product=sku,
                    reason=why,
                )
            )

        if doc["key"] and doc["key"] in review_keys:
            issue("Evento fiscal pendente de conferência.")
            continue
        if doc["status"] != "booked":
            issue("Documento ainda não escriturado.")
            continue
        items = json.loads(doc["items_json"])
        service = doc["model"] == "NFSE"
        if not items and service:
            sb = extra.get("service_bookkeeping") or {}
            items = [
                {
                    "code": sb.get("service_code"),
                    "description": sb.get("description") or "Serviço",
                    "quantity": "1",
                    "unit": "DOC",
                    "total": Decimal(doc["total_cents"]) / 100,
                }
            ]
        if not items:
            issue("Documento sem itens individualizados.")
            continue
        try:
            amounts, allocated = item_amounts(items, Decimal(doc["total_cents"]) / 100)
        except (ValueError, InvalidOperation, TypeError, AttributeError):
            issue("Valores de itens ou rateio de cabeçalho inconsistentes.")
            continue
        partner = doc["partner_tax_id"] or doc["partner_name"]
        for idx, (item, amount) in enumerate(zip(items, amounts)):
            code = str(item.get("code") or "").strip()
            unit = str(item.get("unit") or "").strip().upper()
            owner = (extra.get("issuer") or {}).get("tax_id") or (
                partner if side == "incoming" else company["tax_id"]
            )
            if (item.get("raw_fields") or {}).get("COD_ITEM"):
                owner = company["tax_id"]
            m = catalog.get(item.get("master_id"))
            if not m and owner == company["tax_id"]:
                m = internal_codes.get(("service" if service else "product", code))
            if not code and not m:
                issue("Item sem código de origem ou cadastro de produto.")
                continue
            origin = digest([owner, code or str(m["id"]), unit])
            source_master = m["id"] if m else None
            binding = rules.get("alias:" + origin, {})
            resolved = catalog.get(binding.get("master_id"))
            if (
                not resolved
                and not service
                and owner not in own_issuers
                and (m is None or m["id"] not in protected and m["data"].get("import_identity"))
            ):
                gtin = commercial_gtin(
                    item.get("barcode") or (item.get("declared_product_fields") or {}).get("cEAN")
                )
                resolved = by_gtin.get((gtin, unit))
            m = resolved or m
            sku = str(m["id"]) if m and m["kind"] in {"product", "service"} else "orig-" + origin
            name = m["name"] if m else item.get("description") or code
            is_service = service or bool(m and m["kind"] == "service")
            base_unit = str((m["data"].get("unit") if m else "") or unit).upper()
            origins[origin] = dict(
                origin=origin,
                kind=(
                    "service"
                    if service
                    or bool(source_master and catalog[source_master]["kind"] == "service")
                    else "product"
                ),
                issuer=owner,
                code=code,
                description=item.get("description") or name,
                unit=unit,
                source_master=source_master,
                resolved_master=m["id"] if resolved else None,
                destination_name=m["name"] if m else "",
                master_id=binding.get("master_id"),
                factor=binding.get("factor"),
                product=sku,
                version=binding.get("version", 0),
            )
            try:
                q = number(item.get("quantity"), "Quantidade", positive=True) * Decimal(
                    binding.get("factor", "1")
                )
            except DomainError:
                issue("Quantidade ausente ou inválida.", sku)
                continue
            if not unit or (unit != base_unit and not binding):
                issue("Revisar a unidade de origem e o fator de conversão.", sku)
                continue
            cfop = str(item.get("cfop") or doc["cfop"] or "")
            event = (
                ("sale" if side == "outgoing" else "purchase")
                if is_service
                else classify(cfop, day, side, rules)
            )
            if event == "ignore":
                continue
            if event == "pending":
                issue(
                    "Natureza de movimento pendente para o CFOP " + (cfop or "ausente") + ".", sku
                )
                continue
            if amount < 0:
                issue("Valor líquido do item negativo após rateio.", sku)
                continue
            result.append(
                dict(
                    product=sku,
                    name=name,
                    unit=base_unit,
                    service=is_service,
                    date=day,
                    store=st,
                    supplier=partner,
                    partner_name=doc["partner_name"],
                    event=event,
                    qty=q,
                    amount=amount,
                    document_id=doc["id"],
                    document=doc["number"],
                    series=doc["series"],
                    model=doc["model"],
                    key=doc["key"],
                    position=idx + 1,
                    document_version=doc["version"],
                    item=str(item.get("number") or idx + 1),
                    cfop=cfop,
                    allocated=allocated,
                    origin=origin,
                )
            )
    return result, issues, origins, stores
