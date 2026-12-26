"""Fiscal analysis views, controls and exports share one domain calculation."""

import json
from uuid import UUID

from fastapi import Body, Query, Request
from fastapi.responses import Response

from .core import DomainError, audit, digest, now, pack
from .permissions import effect
from .product_analysis import Analysis, COLUMNS, PURCHASE, REPORTS, params
from .product_analysis_data import records, save_record
from .product_pricing import AutomaticPricing
from .rtc_calendar import rtc_test_only
from .report_exports import export_report

ROUTINE = "fiscal.product_analysis"
SCENARIOS = "product-analysis-scenario-v1"


def query_args(request):
    values = dict(request.query_params)
    for field in ("products", "suppliers"):
        values[field] = request.query_params.getlist(field)
    return values


def page_rows(rows, page, size):
    start = (page - 1) * size
    return {"rows": rows[start : start + size], "count": len(rows), "page": page, "size": size}


def public_row(row):
    return {k: v for k, v in row.items() if not k.startswith("_") and k != "sku"}


def scenario_record(conn, cid, key):
    item = conn.execute(
        "SELECT result_json FROM operations WHERE company_id=? AND scope=? AND key=?",
        (cid, SCENARIOS, key),
    ).fetchone()
    if not item:
        raise DomainError("Cenário não localizado nesta empresa.", 404)
    return json.loads(item["result_json"])


def scenario_display_note(s):
    # Historical saved simulations retain their exact original values. A
    # pre-calendar snapshot must not be mistaken for a current cash price.
    if rtc_test_only(s.get("premises", {}).get("target"), "cbs") and s.get("rtc_test_period") is not True:
        return ("Cenário histórico anterior à adequação do calendário: não usar como preço efetivo "
                "de janeiro/fevereiro de 2027. Recalcule. " + s["note"])
    return s["note"]


def build_export(core, cid, kind, format, raw):
    with core.db.read(snapshot=True) as conn:
        effect(conn, cid, ROUTINE, "read")
        effect(conn, cid, ROUTINE, "print" if format == "pdf" else "export")
        filters = params(raw)
        if kind == "projection":
            from .core import company_row

            s = scenario_record(conn, cid, raw.get("scenario", ""))
            rows = s["rows"]
            note = scenario_display_note(s)
            f = s["filters"] | {"premissas": s["premises"], "gerado_em": s["created_at"]}
            start, end = s["start"], s["end"]
            name = company_row(conn, cid)["name"]
        else:
            a = Analysis(conn, cid, filters)
            rows = a.report(kind)
            name = a.company["name"]
            start, end = a.start, a.end
            note = "Dados escriturados. Valores monetários em reais. Campo vazio representa informação insuficiente."
            f = {
                "agrupamento": (
                    "Fornecedor → produto"
                    if filters["order"] == "supplier"
                    else "Produto → fornecedor"
                ),
                "estabelecimento": "Todos",
            }
            f.update(
                produtos=[a.names.get(k, (k,))[0] for k in sorted(filters["products"])],
                fornecedores=[a.partners.get(k, k) for k in sorted(filters["suppliers"])],
            )
            if filters["store"] is not None:
                f["estabelecimento"] = a.stores.get(filters["store"])
            if kind in ("abcd", "margin_curve"):
                f.update(
                    criterio="margin" if kind == "margin_curve" else filters["criterion"],
                    limites=[float(x) for x in filters["limits"]]
                )
            if kind == "inventory":
                f["corte"] = a.cut
            if kind in ("inventory", "abcd", "sales", "summary"):
                f["método"] = (
                    "Custo médio móvel por produto e estabelecimento. Giro em unidades sobre a média diária dos saldos de encerramento."
                )
            if a.issues:
                note += " Existem pendências de cobertura ou classificação. Confira a análise antes de utilizar os totais."
        sum_keys = {
            "summary": ("gross_cents", "purchase_cents", "sales_cents", "margin_cents"),
            "sales": ("sales_cents", "cost_cents", "margin_cents"),
            "purchases": ("gross_cents", "credit_cents", "purchase_cents"),
            "inventory": ("inventory_cents",),
        }.get(kind, ())
        totals = {}
        for key in sum_keys:
            values = [
                r[key]
                for r in rows
                if kind != "summary" or r["coverage"] != "Sem movimento identificado"
            ]
            totals[key] = sum(values) if values and None not in values else None
        report = dict(
            kind="product-analysis-" + kind,
            title=REPORTS[kind],
            company_name=name,
            start=start,
            end=end,
            rows=[public_row(r) for r in rows],
            labels=COLUMNS,
            filters=f,
            totals=totals,
            scope_note=note,
        )
    data, mime = export_report(report, format)
    return data, mime


def register(app, core, actor):
    base = "/api/companies/{cid}/product-analysis"
    from .product_analysis_exports import register_queue

    register_queue(app, core, base)

    @app.get(base)
    def view(
        cid: int,
        request: Request,
        model: str = "dashboard",
        page: int = Query(1, ge=1),
        size: int = Query(50, ge=1, le=500),
        related_page: int = Query(1, ge=1),
    ):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            if model not in {"dashboard", *REPORTS}:
                raise DomainError("Visão desconhecida.")
            a = Analysis(conn, cid, params(query_args(request)))
            is_dash = model == "dashboard"
            if model == "projection":
                raise DomainError("Selecione um cenário salvo.")
            if is_dash:
                moved = {event["product"] for event in a.current}
                rows = [row for row in a.products if row["sku"] in moved]
            else:
                rows = a.report(model)
            payload = page_rows(rows, page, size)
            if is_dash:
                payload["monthly"] = a.report("summary")
                sales_products = {e["product"] for e in a.sales}
                sold = [r for r in rows if r["sku"] in sales_products]
                payload["top_sales"] = [
                    {k: row[k] for k in ("sku", "name", "code", "sales_cents")}
                    for row in sorted(sold, key=lambda r: -r["sales_cents"])[:5]
                ]
                payload["summary"] = {}
                for k in (
                    "sales_cents",
                    "gross_cents",
                    "purchase_cents",
                    "margin_cents",
                    "inventory_cents",
                ):
                    source = sold if k == "margin_cents" else rows
                    if k == "inventory_cents":
                        source = [r for r in a.products if not a.names[r["sku"]][2]]
                    vals = [r[k] for r in source]
                    payload["summary"][k] = None if not vals or None in vals else sum(vals)
            if model == "purchases" and request.query_params.get("related", "1") == "1":
                payload["related"] = page_rows(a.report("sales"), related_page, size)
            payload.update(
                columns=COLUMNS,
                models=REPORTS,
                pending_count=len(a.period_issues),
                pending=a.period_issues[:50],
                scope="Documentos escriturados em produção. Células sem valor indicam informação insuficiente.",
            )
            return payload

    @app.get(base + "/options")
    def options(
        cid: int,
        request: Request,
        kind: str = "products",
        q: str = "",
        page: int = Query(1, ge=1),
        size: int = Query(50, ge=1, le=500),
    ):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            filters = params(query_args(request))
            # Search evidence without replaying stock history for every keystroke.
            from .product_analysis_data import masters, source_rows, month_end

            catalog = masters(conn, cid)
            rules = records(conn, cid)
            if kind == "stores":
                from .core import company_row

                stores = {
                    0: company_row(conn, cid)["name"],
                    **{n: m["name"] for n, m in catalog.items() if m["kind"] == "establishment"},
                }
            elif kind != "masters":
                ev, _, origins, stores = source_rows(
                    conn,
                    cid,
                    max(month_end(filters["end"]), filters["cut"]),
                    filters["store"],
                    rules,
                    catalog,
                    filters["start"] + "-01"
                    if kind == "suppliers" or (kind == "products" and filters["suppliers"])
                    else "0001-01-01",
                )
            if kind == "suppliers":
                choices = {
                    e["supplier"]: e["partner_name"]
                    for e in ev
                    if e["date"] <= month_end(filters["end"])
                    and e["event"] in PURCHASE
                    and (not filters["products"] or e["product"] in filters["products"])
                }
                result = [{"id": k, "name": v, "detail": k} for k, v in choices.items()]
            elif kind == "stores":
                result = [{"id": str(k), "name": v, "detail": ""} for k, v in stores.items()]
            elif kind == "origins":
                result = [
                    dict(
                        x,
                        id=x["origin"],
                        name=x["description"],
                        detail=f"{x['issuer']} · {x['code']} · {x['unit']}",
                    )
                    for x in origins.values()
                ]
            elif kind in ("products", "masters"):
                choices = {
                    str(n): (m["name"], m["code"], m["data"].get("unit", ""))
                    for n, m in catalog.items()
                    if m["active"] and m["kind"] in ("product", "service")
                }
                if kind == "products":
                    for e in ev:
                        choices.setdefault(
                            e["product"], (e["name"], origins[e["origin"]]["code"], e["unit"])
                        )
                    if filters["suppliers"]:
                        supplied = {
                            e["product"] for e in ev
                            if e["event"] in PURCHASE and e["supplier"] in filters["suppliers"]
                            and e["date"] <= month_end(filters["end"])
                        }
                        choices = {k: v for k, v in choices.items() if k in supplied}
                result = [
                    {"id": k, "name": v[0], "detail": v[1] + " · " + v[2]}
                    for k, v in choices.items()
                ]
            else:
                raise DomainError("Filtro desconhecido.")
            needle = q.strip().casefold()
            found = sorted(
                (
                    x
                    for x in result
                    if needle in (x["name"] + " " + x["detail"] + " " + x["id"]).casefold()
                ),
                key=lambda x: (x["name"].casefold(), x["id"]),
            )
            return page_rows(found, page, size)

    @app.get(base + "/controls")
    def controls(cid: int):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            # Documentary values are returned on the respective item.
            return {
                k: v
                for k, v in records(conn, cid).items()
                if v["kind"] not in ("evidence", "alias")
            }

    @app.put(base + "/controls/{kind}")
    def control(cid: int, kind: str, request: Request, payload: dict = Body(...)):
        with core.db.transaction() as conn:
            effect(conn, cid, ROUTINE, "edit")
            if kind in ("pricing", "policy", "operation", "alias"):
                effect(conn, cid, "fiscal.parameters", "edit")
            return save_record(conn, cid, kind, payload, actor(request))

    @app.get(base + "/documents/{did}/assisted")
    def assisted(cid: int, did: int):
        from .assisted_panel import history, positions_sql
        from .assisted_store import BETA

        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            effect(conn, cid, "fiscal.assessments", "read")
            doc = conn.execute(
                "SELECT key,period FROM documents WHERE company_id=? AND id=?", (cid, did)
            ).fetchone()
            if not doc:
                raise DomainError("Documento não localizado.", 404)
            rows = history(conn, cid, BETA, doc["key"]) if doc["key"] else []
            args = (cid, BETA, doc["period"], "api", cid, BETA, cid, "1", cid, BETA, doc["key"])
            position = (
                conn.execute(
                    positions_sql(conn)
                    + " SELECT status,xml_cbs,debit,credit,appropriated,xml_ibs,ibs_change,conflict FROM compared WHERE doc=?",
                    args,
                ).fetchone()
                if rows
                else None
            )
            return {
                "environment": BETA,
                "rows": rows,
                "position": dict(position) if position else None,
                "note": "Posição oficial por documento e competência no ambiente de produção. Os retornos são versões e não devem ser somados nem rateados automaticamente entre os itens.",
            }

    @app.get(base + "/scenarios")
    def scenarios(cid: int):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            entries = conn.execute(
                "SELECT key,result_json FROM operations WHERE company_id=? AND scope=? ORDER BY created_at DESC",
                (cid, SCENARIOS),
            )
            return [
                {"id": r["key"], "name": scenario_display_note(s), "date": s["created_at"]}
                for r in entries
                for s in [json.loads(r["result_json"])]
            ]

    @app.get(base + "/scenarios/{key}")
    def stored(cid: int, key: str):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            s = scenario_record(conn, cid, key)
            return s | {"note": scenario_display_note(s)}

    @app.get(base + "/automatic-pricing")
    def automatic_pricing(
        cid: int,
        request: Request,
        target: str,
        for_sku: str = "",
        supplier: str = "",
        page: int = Query(1, ge=1),
        size: int = Query(25, ge=1, le=100),
    ):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            filters = params(query_args(request))
            pricing = AutomaticPricing(conn, cid, filters, target)
            a = pricing.analysis
            items = [r for r in a.products if filters["products"] or a.current_by_sku.get(r["sku"])]
            data = page_rows(items, page, size)
            data["rows"] = [
                pricing.resolve(r["sku"], supplier if r["sku"] == for_sku else "")
                for r in data["rows"]
            ]
            return data

    @app.get(base + "/projection")
    def preview(cid: int, request: Request):
        with core.db.read(snapshot=True) as conn:
            effect(conn, cid, ROUTINE, "read")
            raw = query_args(request)
            a = Analysis(conn, cid, params(raw), pricing=True)
            s = a.projection({k: v for k, v in raw.items() if k in SCENARIO_FIELDS})
            return s | {"preview_hash": digest(s)}

    @app.post(base + "/scenarios", status_code=201)
    def save_scenario(cid: int, request: Request, payload: dict = Body(...)):
        with core.db.transaction() as conn:
            effect(conn, cid, ROUTINE, "create")
            base_filters = payload.get("filters")
            premises = payload.get("premises")
            if (
                not isinstance(base_filters, dict)
                or not isinstance(premises, dict)
                or set(premises) - SCENARIO_FIELDS
            ):
                raise DomainError("Filtros ou premissas inválidos.")

            # The caller reuses its UUID on a retry. Never overwrite a prior scenario.
            try:
                key = str(UUID(str(payload.get("request_id"))))
            except ValueError:
                raise DomainError("Identificador da simulação inválido.") from None
            automatic = payload.get("mode", "manual") == "automatic"
            if payload.get("mode", "manual") not in ("manual", "automatic") or (
                automatic
                and (
                    set(premises) - {"sku", "target", "supplier"}
                    or not {"sku", "target"} <= set(premises)
                    or not all(isinstance(v, str) for v in premises.values())
                )
            ):
                raise DomainError("Modo ou premissas inválidos.")
            identity = {"filters": base_filters, "premises": premises}
            if automatic:
                identity["mode"] = "automatic"
            fingerprint = digest(identity)
            existing = conn.execute(
                "SELECT request_hash,result_json FROM operations WHERE company_id=? AND scope=? AND key=?",
                (cid, SCENARIOS, key),
            ).fetchone()
            if existing:
                if existing["request_hash"] != fingerprint:
                    raise DomainError("Identificador já utilizado para outro cenário.", 409)
                return {"id": key, **json.loads(existing["result_json"])}
            if automatic:
                pricing = AutomaticPricing(conn, cid, params(base_filters), premises["target"])
                s = pricing.resolve(premises["sku"], premises.get("supplier", ""))["result"]
                expected = s.pop("preview_hash") if s else None
            else:
                a = Analysis(conn, cid, params(base_filters), pricing=True)
                s = a.projection(premises)
                expected = digest(s)
            if not expected or payload.get("preview_hash") != expected:
                raise DomainError("A base mudou. Confira novamente o cenário.", 409)
            s.update(created_at=now(), actor=actor(request), filters=base_filters)
            cur = conn.execute(
                "INSERT INTO operations(company_id,scope,key,request_hash,result_json,created_at) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (cid, SCENARIOS, key, fingerprint, pack(s), s["created_at"]),
            )
            if cur.rowcount == 0:
                old = conn.execute(
                    "SELECT request_hash FROM operations WHERE company_id=? AND scope=? AND key=?",
                    (cid, SCENARIOS, key),
                ).fetchone()
                if old[0] != fingerprint:
                    raise DomainError("Identificador já utilizado para outro cenário.", 409)
                return {"id": key, **scenario_record(conn, cid, key)}
            audit(
                conn,
                cid,
                actor(request),
                "create",
                "product-analysis-scenario",
                key,
                {"target": premises["target"]},
            )
            return {"id": key, **s}

    @app.get(base + "/reports/{kind}/{format}")
    def export(cid: int, kind: str, format: str, request: Request, scenario: str = ""):
        if kind not in REPORTS or format not in ("pdf", "xlsx"):
            raise DomainError("Relatório ou formato inválido.")
        data, mime = build_export(core, cid, kind, format, query_args(request))
        return Response(
            data,
            media_type=mime,
            headers={
                "Content-Disposition": f'inline; filename="{kind}.{format}"',
                "Cache-Control": "no-store",
            },
        )


SCENARIO_FIELDS = {
    "sku",
    "supplier",
    "target",
    "unit_cost",
    "current_price",
    "target_margin",
    "inside",
    "ibs",
    "cbs",
    "expense",
    "fixed_expense",
    "commission",
    "taxable",
    "basis",
    "commission_basis",
    "buyer_credit",
    "regime",
}
