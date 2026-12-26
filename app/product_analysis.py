"""Historical product analysis. Unknown quantity/cost/coverage stays unknown."""

from collections import defaultdict
from functools import cached_property
from datetime import date
from decimal import Decimal, ROUND_CEILING

from .core import DomainError, company_row, iso_date, period
from .rtc_calendar import rtc_test_only, transition_reference
from .product_analysis_data import (
    ONE,
    ZERO,
    cents,
    masters,
    month_end,
    number,
    records,
    source_rows,
)

PRICING_TEST_NOTE = (" Janeiro e fevereiro de 2027: IBS/CBS de teste não compõem o preço, "
                     "não geram cobrança ou crédito do adquirente. Tributos anteriores seguem as premissas revisadas. "
                     "Calendário sujeito ao referendo do STF.")

LABELS = {
    "purchase": "Compra",
    "sale": "Venda",
    "purchase_return": "Devolução de compra",
    "sale_return": "Devolução de venda",
    "transfer_in": "Transferência recebida",
    "transfer_out": "Transferência enviada",
    "loss": "Perda",
    "other_in": "Outra entrada",
    "other_out": "Outra saída",
}
IN = {"purchase", "sale_return", "transfer_in", "other_in"}
PURCHASE = {"purchase", "purchase_return"}
SALES = {"sale", "sale_return"}
REPORTS = {
    "summary": "Resumo executivo",
    "purchases": "Compras por fornecedor",
    "sales": "Vendas por produto",
    "abcd": "Curva ABCD e giro",
    "margin_curve": "Curva ABCD de margem",
    "inventory": "Inventário valorizado",
    "movements": "Movimentações",
    "projection": "Projeção de margem",
}
COLUMNS = {
    "sku": "Identificador interno",
    "code": "Código do produto",
    "net_revenue_cents": "Receita após tributos",
    "gross_cents": "Compras documentadas",
    "credit_cents": "Créditos nas compras",
    "series": "Série",
    "cfop": "CFOP",
    "calculation": "Base do cálculo",
    "tax_cents": "Tributos sobre venda",
    "expense_cents": "Despesas variáveis",
    "participant": "Participante",
    "transfer": "Estabelecimento vinculado",
    "change": "Variação no período",
    "name": "Descrição",
    "unit": "Unidade",
    "supplier": "Fornecedor",
    "period": "Competência",
    "quantity": "Quantidade",
    "purchased": "Quantidade comprada",
    "sold": "Quantidade vendida",
    "sales_cents": "Vendas após devoluções",
    "purchase_cents": "Compras líquidas",
    "cost_cents": "Custo vendido",
    "margin_cents": "Margem de contribuição",
    "margin_pct": "Margem sobre vendas (%)",
    "average_cents": "Custo médio unitário",
    "last_cents": "Último custo unitário",
    "last_date": "Última compra",
    "balance": "Saldo no corte",
    "inventory_cents": "Valor em estoque",
    "physical": "Contagem física",
    "difference": "Diferença",
    "average_stock": "Estoque médio diário",
    "turnover": "Giro no período",
    "class": "Classe",
    "share": "Participação (%)",
    "accumulated": "Acumulado (%)",
    "date": "Data",
    "document": "Documento",
    "item": "Item",
    "event": "Movimento",
    "amount_cents": "Valor do item",
    "store": "Estabelecimento",
    "reason": "Situação",
    "criterion_value": "Valor do critério",
    "source": "Origem",
    "component": "Componente",
    "keep_cents": "Manter total ao cliente",
    "preserve_cents": "Preservar margem",
    "coverage": "Cobertura",
    "price_cents": "Preço médio de venda",
    "line_key": "Item de origem",
}


def total(values):
    values = list(values)
    return None if any(v is None for v in values) else sum(values, ZERO)


def fmt(n):
    return None if n is None else float(round(n, 6))


def days(s):
    return date.fromisoformat(s).toordinal()


def params(raw):
    start = period(raw.get("start"))
    end = period(raw.get("end"))
    if start > end:
        raise DomainError("A competência inicial deve anteceder a final.")
    out = {
        "start": start,
        "end": end,
        "cut": iso_date(raw.get("cut") or month_end(end)),
        "store": (
            None
            if raw.get("store") in ("", None)
            else int(number(raw["store"], "Estabelecimento", "2147483647"))
        ),
        "criterion": raw.get("criterion", "sales"),
        "order": raw.get("order", "product"),
        "class": raw.get("class", ""),
    }
    out["side"] = raw.get("side", "")
    if out["side"] not in ("", "entry", "sale"):
        raise DomainError("Recorte de movimentações inválido.")
    if (
        out["criterion"] not in ("sales", "margin", "quantity")
        or out["order"] not in ("product", "supplier")
        or out["class"] not in ("", "A", "B", "C", "D")
    ):
        raise DomainError("Critério, classe ou agrupamento inválido.")
    if raw.get("store") not in (None, "") and not str(raw["store"]).isdecimal():
        raise DomainError("Estabelecimento inválido.")
    if not isinstance(raw.get("limits", ""), str):
        raise DomainError("Limites inválidos.")
    limits = raw.get("limits", "70,90,97").split(",")
    out["limits"] = [number(x, "Limite", "100") for x in limits]
    if len(limits) != 3 or not ZERO < out["limits"][0] < out["limits"][1] < out["limits"][2] < 100:
        raise DomainError("Informe três limites crescentes entre 0 e 100.")
    for key in ("products", "suppliers"):
        ids = raw.get(key, [])
        if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
            raise DomainError("Seleção de filtros inválida.")
        out[key] = set(ids)
    return out


class Analysis:

    def __init__(self, conn, cid, filters, *, pricing=False):
        self.f = filters
        self.company = dict(company_row(conn, cid))
        self.rules = records(conn, cid)
        self.catalog = masters(conn, cid)
        self.start = filters["start"] + "-01"
        self.end = month_end(filters["end"])
        self.cut = filters["cut"]
        self.events, self.issues, self.origins, self.stores = source_rows(
            conn, cid, max(self.end, self.cut), None, self.rules, self.catalog
        )
        self.link_transfers()
        self.periods = {
            r["period"]: r["closed"]
            for r in conn.execute(
                "SELECT period,closed FROM period_locks WHERE company_id=? AND module='fiscal' AND period>=? AND period<=?",
                (cid, filters["start"], filters["end"]),
            )
        }
        self.profile = defaultdict(list)
        self.covers = defaultdict(list)
        anchors = defaultdict(list)
        self.counts = {}
        for r in self.rules.values():
            kind = r.get("kind")
            if kind == "policy":
                self.profile[str(r["master_id"])].append(r)
            if kind == "coverage":
                self.covers[r["store"]].append((r["from"], r["date"]))
            if kind in ("opening", "adjust") and r["date"] <= max(self.end, self.cut):
                anchors[(str(r["master_id"]), r["store"])].append(r)
            if kind == "count" and r["date"] == self.cut:
                self.counts[(str(r["master_id"]), r["store"])] = Decimal(r["quantity"])
        self.codes = {
            str(n): (m["data"].get("import_identity") or {}).get("code", m["code"])
            for n, m in self.catalog.items()
        }
        self.names = {}
        self.partners = {}
        grouped = defaultdict(list)
        for e in self.events:
            self.codes.setdefault(e["product"], self.origins[e["origin"]]["code"])
            self.names[e["product"]] = (e["name"], e["unit"], e["service"])
            grouped[e["product"], e["store"]].append(e)
            if e["event"] in PURCHASE:
                self.partners[e["supplier"]] = e["partner_name"]
        # Include the registered assortment even when the selected period has no sales.
        redirected = {
            o["source_master"]
            for o in self.origins.values()
            if o["resolved_master"] and o["source_master"] != o["resolved_master"]
        }
        anchored = {key[0] for key in anchors} | {key[0] for key in self.counts}
        for n, m in self.catalog.items():
            if (m["active"] and n not in redirected or str(n) in anchored) and m["kind"] in (
                "product",
                "service",
            ):
                self.names.setdefault(
                    str(n), (m["name"], m["data"].get("unit", ""), m["kind"] == "service")
                )
        active_products = set(self.names)
        if filters["products"]:
            active_products &= filters["products"]
        if filters["suppliers"]:
            active_products &= {
                e["product"]
                for e in self.events
                if (pricing or self.start <= e["date"])
                and e["date"] <= self.end
                and filters["store"] in (None, e["store"])
                and e["event"] in PURCHASE
                and e["supplier"] in filters["suppliers"]
            }
        self.selected = active_products
        self.stock = defaultdict(list)
        self.problems = defaultdict(list)
        for x in self.issues:
            if not x.get("informational"):
                self.problems[x["store"], x["product"]].append(x["date"])
        stores_by_product = defaultdict(set)
        for sku, store in grouped.keys() | anchors.keys() | self.counts.keys():
            if sku in self.selected:
                stores_by_product[sku].add(store)
        self.observations = []
        for sku, stores in stores_by_product.items():
            stock = self.ledger(sku, stores, grouped, anchors)
            self.stock[sku] = [row for row in stock if filters["store"] in (None, row["store"])]
        self.issues = [r for r in self.issues if filters["store"] in (None, r["store"])]
        self.period_issues = [
            r
            for r in self.issues
            if self.start <= r["date"] <= self.end
            and (
                not filters["products"]
                and not filters["suppliers"]
                or r["product"] is None
                or r["product"] in self.selected
            )
        ]
        self.current = [
            e
            for e in self.events
            if e["product"] in active_products
            and self.start <= e["date"] <= self.end
            and filters["store"] in (None, e["store"])
        ]
        self.buys = [
            e
            for e in self.current
            if e["event"] in PURCHASE
            and (not filters["suppliers"] or e["supplier"] in filters["suppliers"])
        ]
        self.sales = [e for e in self.current if e["event"] in SALES]
        by_sale = defaultdict(list)
        by_buy = defaultdict(list)
        for e in self.sales:
            by_sale[e["product"]].append(e)
        for e in self.buys:
            by_buy[e["product"]].append(e)
        self.current_by_sku = defaultdict(list)
        for e in self.current:
            self.current_by_sku[e["product"]].append(e)
        self.products = []
        for sku in sorted(active_products, key=lambda s: (self.names[s][0].casefold(), s)):
            outs = by_sale[sku]
            ins = by_buy[sku]
            stock = self.stock[sku]
            q = sum((e["sales_qty"] for e in outs), ZERO)
            rev = sum((e["revenue"] for e in outs), ZERO)
            margin = total(e["margin"] for e in outs)
            bal = total(x["balance"] for x in stock) if stock else None
            avg = total(x["average"] for x in stock) if stock else None
            physical_events = [e for e in self.current_by_sku[sku] if not e["service"]]
            self.products.append(
                dict(
                    code=self.codes[sku],
                    name=self.names[sku][0],
                    change=(
                        fmt(
                            sum(
                                (
                                    e["qty"] * (1 if e["event"] in IN else -1)
                                    for e in physical_events
                                ),
                                ZERO,
                            )
                        )
                        if not self.names[sku][2]
                        else None
                    ),
                    sku=sku,
                    unit=self.names[sku][1],
                    purchased=fmt(sum((e["buy_qty"] for e in ins), ZERO)),
                    sold=fmt(q),
                    gross_cents=cents(total(e["gross"] for e in ins)),
                    purchase_cents=cents(total(e["purchase"] for e in ins)),
                    sales_cents=cents(rev),
                    net_revenue_cents=cents(
                        total(
                            (
                                e["revenue"]
                                - ((-e["tax"]) if e["event"] == "sale_return" else e["tax"])
                                if e["tax"] is not None
                                else None
                            )
                            for e in outs
                        )
                    ),
                    price_cents=cents(rev / q) if q > 0 else None,
                    cost_cents=cents(total(e["cogs"] for e in outs)),
                    expense_cents=cents(total(
                        e["expense"] * (-1 if e["event"] == "sale_return" else 1)
                        if e["expense"] is not None else None for e in outs
                    )),
                    margin_cents=cents(margin),
                    margin_pct=fmt(margin * 100 / rev) if rev > 0 and margin is not None else None,
                    balance=fmt(bal),
                    inventory_cents=cents(total(x["value"] for x in stock)) if stock else None,
                    average_stock=fmt(avg),
                    turnover=fmt(q / avg) if avg and avg > 0 else None,
                )
            )

    def policy(self, sku, day):
        for key in (sku, "0"):
            valid = [p for p in self.profile[key] if p["from"] <= day[:7]]
            if valid:
                return max(valid, key=lambda x: x["from"])
        return {}

    def covered(self, st, start, end):
        cursor = days(start)
        for left, right in sorted(self.covers[st]):
            if days(left) > cursor:
                break
            cursor = max(cursor, days(right) + 1)
            if cursor > days(end):
                return True
        return False

    def link_transfers(self):
        """Match opposite fiscal legs by key, canonical SKU and line. A manual receipt
        carries the posting date of the operator's confirmation of physical receipt."""
        outgoing = {}
        incoming = defaultdict(list)
        for e in self.events:
            identity = (e["key"], e["item"], e["product"])
            if e["event"] == "transfer_out":
                outgoing[e["document_id"], e["position"]] = e
            if e["event"] == "transfer_in" and e["key"]:
                incoming[identity].append(e)
        for (did, pos), source in outgoing.items():
            peers = (
                incoming[source["key"], source["item"], source["product"]] if source["key"] else []
            )
            control = self.rules.get(f"transfer:{did}:{pos}")
            eligible = [
                e
                for e in peers
                if e["qty"] == source["qty"]
                and e["store"] != source["store"]
                and e["date"] >= source["date"]
            ]
            if len(eligible) == 1 and len(peers) == 1:
                receipt = eligible[0]
            elif (
                not peers
                and control
                and control["document_version"] == source["document_version"]
                and control["store"] != source["store"]
            ):
                if control["date"] > max(self.end, self.cut):
                    continue
                receipt = dict(
                    source,
                    event="transfer_in",
                    store=control["store"],
                    date=control["date"],
                    confirmation=control,
                )
                self.events.append(receipt)
            else:
                self.issues.append(
                    dict(
                        date=source["date"],
                        document_id=did,
                        document=source["document"],
                        store=source["store"],
                        product=source["product"],
                        reason="Destino da transferência a conferir.",
                        informational=True,
                    )
                )
                continue
            source["destination"] = receipt["store"]
            receipt["transfer_source"] = source
        self.events.sort(
            key=lambda e: (
                e["date"],
                max(e["document_id"], e.get("transfer_source", {}).get("document_id", 0)),
                int("transfer_source" in e),
                e["position"],
            )
        )

    def ledger(self, sku, stores, grouped, anchors):
        timeline = defaultdict(list)
        for store in stores:
            for e in grouped[sku, store]:
                timeline[e["date"]].append(e)
            for anchor in anchors[sku, store]:
                timeline[anchor["date"]].append(anchor)

        def order(e):
            if "event" not in e:
                return (1, int(e["kind"] == "adjust"), 0, 0)
            src = e.get("transfer_source", {})
            return (
                0,
                max(e["document_id"], src.get("document_id", 0)),
                int(bool(src)),
                e["position"],
            )

        start, end, cut = map(days, (self.start, self.end, self.cut))
        ticks = sorted({*map(days, timeline), start, end + 1, cut + 1})
        previous = ticks[0]
        stock = {
            st: dict(
                store=st,
                qty=None,
                value=None,
                base=None,
                area=ZERO,
                full=True,
                balance=None,
                closing=None,
            )
            for st in stores
        }

        def sound(st, day):
            base = stock[st]["base"]
            if base is None or day < base:
                return False
            if day > base and not self.covered(
                st, date.fromordinal(days(base) + 1).isoformat(), day
            ):
                return False
            return not any(
                base < b <= day for key in ((st, None), (st, sku)) for b in self.problems[key]
            )

        for tick in ticks:
            length = max(0, min(tick, end + 1) - max(previous, start))
            for st, v in stock.items():
                if length:
                    if (
                        v["qty"] is None
                        or v["qty"] < 0
                        or not sound(st, date.fromordinal(min(tick, end + 1) - 1).isoformat())
                    ):
                        v["full"] = False
                    else:
                        v["area"] += v["qty"] * length
                if tick == cut + 1 and sound(st, self.cut):
                    v["balance"], v["closing"] = v["qty"], v["value"]
            if tick > date.max.toordinal():
                break
            day = date.fromordinal(tick).isoformat()
            for e in sorted(timeline.get(day, []), key=order):
                st = e["store"]
                v = stock[st]
                qty = v["qty"]
                value = v["value"]
                if "event" not in e:
                    new = Decimal(e["quantity"])
                    new_value = new * Decimal(e["unit_cost"])
                    self.observations.append(
                        dict(
                            date=day,
                            document="Controle de estoque",
                            item="",
                            name=self.names[sku][0],
                            event=(
                                "Ajuste pela contagem"
                                if e["kind"] == "adjust"
                                else "Saldo de abertura"
                            ),
                            code=self.codes[sku],
                            store=self.stores[st],
                            unit=self.names[sku][1],
                            quantity=fmt(new - qty) if qty is not None else None,
                            balance=fmt(new),
                            inventory_cents=cents(new_value),
                            source=e["actor"],
                            calculation=e["reason"],
                            _control=True,
                            _store=st,
                        )
                    )
                    v.update(qty=new, value=new_value, base=day)
                    continue
                k = e["event"]
                q = e["qty"]
                amount = e["amount"]
                policy = self.policy(sku, day)
                evidence = self.rules.get(f"evidence:{e['document_id']}:{e['position']}", {})
                if evidence.get("document_version") != e["document_version"]:
                    evidence = {}

                def component(name, rate):
                    if evidence.get(name) is not None:
                        return Decimal(evidence[name])
                    if policy.get(rate) is None:
                        return None
                    return Decimal(cents(amount * Decimal(policy[rate]) / 100)) / 100

                credit = component("credit", "purchase_credit")
                net = amount - credit if credit is not None else None
                prior = value / qty if value is not None and qty and qty > 0 else None
                restore = (
                    Decimal(evidence["return_cost"])
                    if evidence.get("return_cost") is not None
                    else None
                )
                cost = prior * q if prior is not None else None
                if k == "purchase":
                    cost = net
                if k in ("sale_return", "purchase_return", "other_in"):
                    cost = restore
                if k == "transfer_in":
                    cost = (
                        e["transfer_source"].get("carrying") if "transfer_source" in e else restore
                    )
                if e["service"]:
                    cost = (
                        restore
                        if restore is not None
                        else (
                            Decimal(policy["service_cost"]) * q
                            if policy.get("service_cost") is not None
                            else None
                        )
                    )
                if cost is not None:
                    cost = Decimal(cents(cost)) / 100
                e.update(
                    buy_qty=q if k == "purchase" else -q if k == "purchase_return" else ZERO,
                    gross=-amount if k == "purchase_return" else amount,
                    purchase=net if k == "purchase" or net is None else -net,
                    sales_qty=-q if k == "sale_return" else q,
                    revenue=-amount if k == "sale_return" else amount,
                    credit=credit,
                    tax=component("tax", "tax_rate"),
                    expense=component("expense", "expense_rate"),
                    evidence=evidence,
                    policy_from=policy.get("from"),
                )
                credible = e["service"] or (
                    qty is not None and (k == "sale_return" or qty >= q) and sound(st, day)
                )
                if k == "transfer_out":
                    e["carrying"] = cost if credible else None
                if k in SALES:
                    e["cogs"] = (
                        (-cost if k == "sale_return" else cost)
                        if credible and cost is not None
                        else None
                    )
                    expenses = total([e["tax"], e["expense"]])
                    e["margin"] = (
                        None
                        if e["cogs"] is None or expenses is None
                        else e["revenue"]
                        - e["cogs"]
                        - (-expenses if k == "sale_return" else expenses)
                    )
                if not e["service"] and qty is not None:
                    sign = 1 if k in IN else -1
                    qty += sign * q
                    value = (
                        None if cost is None or value is None or qty < 0 else value + sign * cost
                    )
                    if qty == 0:
                        value = ZERO
                    if value is not None and value < 0:
                        value = None
                    v.update(qty=qty, value=value)
            previous = tick
        return [
            dict(
                store=st,
                balance=stock[st]["balance"],
                value=stock[st]["closing"],
                average=(
                    stock[st]["area"] / (end - start + 1)
                    if stock[st]["full"] and not self.names[sku][2]
                    else None
                ),
            )
            for st in sorted(stores)
        ]

    def purchase_rows(self):
        groups = defaultdict(list)
        for e in self.buys:
            groups[e["product"], e["supplier"]].append(e)
        rows = []
        for (sku, supplier), g in groups.items():
            buys = [e for e in g if e["event"] == "purchase"]
            qty = sum((e["qty"] for e in buys), ZERO)
            amt = total(e["purchase"] for e in buys)
            last = buys[-1] if buys else None
            rows.append(
                dict(
                    sku=sku,
                    code=self.codes[sku],
                    name=self.names[sku][0],
                    supplier=self.partners[supplier],
                    unit=self.names[sku][1],
                    quantity=fmt(sum((e["buy_qty"] for e in g), ZERO)),
                    gross_cents=cents(total(e["gross"] for e in g)),
                    credit_cents=cents(
                        total(
                            (
                                (e["credit"] if e["event"] == "purchase" else -e["credit"])
                                if e["credit"] is not None
                                else None
                            )
                            for e in g
                        )
                    ),
                    purchase_cents=cents(total(e["purchase"] for e in g)),
                    average_cents=cents(amt / qty) if qty and amt is not None else None,
                    last_date=last["date"] if last else None,
                    last_cents=(
                        cents(last["purchase"] / last["qty"])
                        if last and last["purchase"] is not None
                        else None
                    ),
                    _supplier=supplier,
                )
            )
        if self.f["order"] == "supplier":
            return [
                dict(supplier=r["supplier"], **{k: v for k, v in r.items() if k != "supplier"})
                for r in sorted(rows, key=lambda r: (r["supplier"], r["name"]))
            ]
        return sorted(rows, key=lambda r: (r["name"], r["supplier"]))

    def abc(self, margin_only=False):
        key = {"sales": "sales_cents", "margin": "margin_cents", "quantity": "sold"}[
            "margin" if margin_only else self.f["criterion"]
        ]
        products = self.products
        if margin_only:
            sold_products = {event["product"] for event in self.sales}
            products = [row for row in products if row["sku"] in sold_products]
        units = {x["unit"] for x in products if x["sold"]}
        if key == "sold" and len(units) > 1:
            raise DomainError("Selecione produtos de mesma unidade para a curva por quantidade.")
        positive = sum(max(x[key] or 0, 0) for x in products)
        acc = ZERO
        rows = []
        for x in sorted(products, key=lambda x: (x[key] is None, -(x[key] or 0), x["sku"])):
            v = x[key]
            share = (
                Decimal(str(max(v or 0, 0))) * 100 / Decimal(str(positive)) if positive else ZERO
            )
            grade = (
                None
                if v is None
                else ("D" if v <= 0 else "ABCD"[sum(acc >= lim for lim in self.f["limits"])])
            )
            acc += share
            if not self.f["class"] or self.f["class"] == grade:
                row = dict(
                    sku=x["sku"],
                    code=x["code"],
                    name=x["name"],
                    unit=x["unit"],
                    **{"class": grade},
                    share=fmt(share) if v is not None else None,
                    accumulated=fmt(acc) if v is not None else None,
                )
                if margin_only:
                    row["margin_cents"] = v
                else:
                    row.update(
                        criterion_value=v if key == "sold" or v is None else v / 100,
                        average_stock=x["average_stock"],
                        turnover=x["turnover"],
                    )
                rows.append(row)
        return rows

    def report(self, kind):
        if kind == "purchases":
            return self.purchase_rows()
        if kind == "abcd":
            return self.abc()
        if kind == "margin_curve":
            return self.abc(margin_only=True)
        if kind == "sales":
            sold_products = {e["product"] for e in self.sales}
            return [
                {
                    k: x[k]
                    for k in (
                        "sku",
                        "code",
                        "name",
                        "unit",
                        "sold",
                        "price_cents",
                        "sales_cents",
                        "net_revenue_cents",
                        "cost_cents",
                        "expense_cents",
                        "margin_cents",
                        "margin_pct",
                    )
                }
                for x in self.products
                if x["sku"] in sold_products
            ]
        if kind == "inventory":
            rows = []
            for p in self.products:
                sku = p["sku"]
                if self.names[sku][2]:
                    continue
                for x in self.stock[sku] or [
                    {"store": self.f["store"], "balance": None, "value": None}
                ]:
                    q = x["balance"]
                    physical = self.counts.get((sku, x["store"]))
                    rows.append(
                        dict(
                            sku=sku,
                            code=self.codes[sku],
                            name=p["name"],
                            store=self.stores.get(x["store"], "Sem movimento identificado"),
                            unit=p["unit"],
                            balance=fmt(q),
                            average_cents=(
                                cents(x["value"] / q) if q and x["value"] is not None else None
                            ),
                            inventory_cents=cents(x["value"]),
                            physical=fmt(physical),
                            difference=(
                                fmt(physical - q)
                                if physical is not None and q is not None
                                else None
                            ),
                        )
                    )
            return rows
        if kind == "movements":
            rows = [
                dict(
                    date=e["date"],
                    document=e["document"],
                    item=e["item"],
                    name=e["name"],
                    code=self.codes[e["product"]],
                    event=LABELS[e["event"]],
                    series=e["series"],
                    cfop=e["cfop"],
                    store=self.stores.get(e["store"], str(e["store"])),
                    participant=e["partner_name"],
                    unit=e["unit"],
                    quantity=fmt(e["qty"] * (1 if e["event"] in IN else -1)),
                    amount_cents=cents(e["amount"]),
                    calculation=(
                        "Evidência do item: " + e["evidence"]["reason"] if e["evidence"] else ""
                    )
                    + (" · Premissas desde " + e["policy_from"] if e["policy_from"] else "")
                    or "Sem premissas de custo e tributos",
                    credit_cents=cents(e["credit"]) if e["event"] in PURCHASE else None,
                    tax_cents=cents(e["tax"]) if e["event"] in SALES else None,
                    expense_cents=cents(e["expense"]) if e["event"] in SALES else None,
                    transfer=(
                        "De " + self.stores[e["transfer_source"]["store"]]
                        if "transfer_source" in e
                        else "Para " + self.stores[e["destination"]] if "destination" in e else None
                    ),
                    _kind=e["event"],
                    _receipt=bool(e.get("confirmation")),
                    _transfer=self.rules.get(f"transfer:{e['document_id']}:{e['position']}"),
                    _store=e["store"],
                    source=(
                        "Recebimento de transferência confirmado"
                        if e.get("confirmation")
                        else "Rateio de cabeçalho" if e["allocated"] else "Item escriturado"
                    ),
                    _doc=e["document_id"],
                    _position=e["position"],
                    _version=e["document_version"],
                    _origin=e["origin"],
                    _key=e["key"],
                    _evidence=e["evidence"],
                )
                for e in self.current
                if e["event"] not in PURCHASE
                or not self.f["suppliers"]
                or e["supplier"] in self.f["suppliers"]
            ]
            if self.f.get("side") == "entry":
                rows = [r for r in rows if r["_kind"] in PURCHASE]
            elif self.f.get("side") == "sale":
                rows = [r for r in rows if r["_kind"] in SALES]
            else:
                rows.extend(
                    r
                    for r in self.observations
                    if self.start <= r["date"] <= self.end
                    and self.f["store"] in (None, r["_store"])
                )
            return sorted(rows, key=lambda r: (r["date"], r.get("_control", False)))
        if kind != "summary":
            raise DomainError("Modelo de relatório inválido.")
        buys = defaultdict(list)
        sales = defaultdict(list)
        for e in self.buys:
            buys[e["date"][:7]].append(e)
        for e in self.sales:
            sales[e["date"][:7]].append(e)
        out = []
        incomplete = {r["date"][:7] for r in self.period_issues}
        y, m = map(int, self.f["start"].split("-"))
        while (y, m) <= tuple(map(int, self.f["end"].split("-"))):
            key = f"{y:04}-{m:02}"
            b, s = buys[key], sales[key]
            observed = bool(b or s)
            out.append(
                dict(
                    period=key,
                    purchase_cents=cents(total(e["purchase"] for e in b)) if observed else None,
                    sales_cents=cents(total(e["revenue"] for e in s)) if observed else None,
                    margin_cents=cents(total(e["margin"] for e in s)) if s else None,
                    gross_cents=cents(total(e["gross"] for e in b)) if observed else None,
                    coverage=(
                        "Parcial · pendências"
                        if key in incomplete
                        else (
                            ("Fechada" if self.periods.get(key) else "Aberta")
                            if observed
                            else "Sem movimento identificado"
                        )
                    ),
                )
            )
            m = m % 12 + 1
            y += int(m == 1)
        return out

    @cached_property
    def replacement_purchases(self):
        latest = {}
        for e in self.events:
            if (
                e["event"] == "purchase"
                and e["product"] in self.selected
                and e["date"] <= self.end
                and self.f["store"] in (None, e["store"])
                and (not self.f["suppliers"] or e["supplier"] in self.f["suppliers"])
            ):
                latest[e["product"], e["supplier"]] = e
                latest[e["product"], ""] = e
        return latest

    def projection(self, s):
        sku = s.get("sku")
        supplier = s.get("supplier", "")
        if not isinstance(sku, str) or sku not in self.selected:
            raise DomainError("Selecione um produto do recorte.")
        target = period(s.get("target"))
        if target <= self.f["end"]:
            raise DomainError("A competência projetada deve ser posterior ao histórico.")
        outs = [x for x in self.current_by_sku[sku] if x["event"] in SALES]
        q = sum((x["sales_qty"] for x in outs), ZERO)
        manual = s.get("current_price") not in (None, "")
        if not q > 0 and not manual:
            raise DomainError("Sem volume vendido positivo. Informe preço e margem de referência.")
        current = (
            number(s["current_price"], "Preço de referência", positive=True)
            if manual
            else sum(e["revenue"] for e in outs) / q
        )
        margins = total(e["margin"] for e in outs)
        if s.get("target_margin") not in (None, ""):
            raw_goal = str(s["target_margin"])
            goal = number(raw_goal.removeprefix("-"), "Margem-alvo")
            if raw_goal.startswith("-"):
                goal = -goal
        elif q > 0 and margins is not None:
            goal = margins / q
        else:
            raise DomainError("Margem histórica incompleta. Informe a margem-alvo por unidade.")
        last = self.replacement_purchases.get((sku, supplier))
        if s.get("unit_cost") not in (None, ""):
            cost = number(s["unit_cost"], "Custo de reposição")
            origin = "Custo informado"
        elif last and last["purchase"] is not None:
            cost = last["purchase"] / last["qty"]
            origin = f"Compra {last['document']} de {last['date']}"
        else:
            raise DomainError("Informe o custo de reposição ou confira o crédito da última compra.")

        def rate(k):
            return number(s.get(k), k, "100") / 100

        inside = rate("inside")
        ibs = rate("ibs")
        cbs = rate("cbs")
        expense = rate("expense")
        commission = rate("commission")
        # The user supplies the taxable share of the operation for the target period.
        taxable = rate("taxable")
        test_only = rtc_test_only(target, "cbs")
        stated_multiplier = ONE + (ibs + cbs) * taxable
        # A rate used for documentary testing does not increase the customer
        # total, reduce the contribution margin, or establish buyer credit.
        multiplier = ONE if test_only else stated_multiplier
        basis = s.get("basis")
        cb = s.get("commission_basis")
        regime = s.get("regime", "regular")
        if regime not in ("regular", "das", "simples_regular") or (
            regime == "das" and (ibs or cbs)
        ):
            raise DomainError(
                "No cenário integral no DAS, informe somente a carga por dentro e o crédito equivalente."
            )
        if basis not in ("total", "operation") or cb not in ("total", "operation"):
            raise DomainError("Confira a base das despesas e da comissão.")
        fee = expense * (multiplier if basis == "total" else ONE) + commission * (
            multiplier if cb == "total" else ONE
        )
        divisor = ONE - inside - fee
        if divisor <= 0:
            raise DomainError("As despesas e os tributos consumiriam todo o preço.")
        fixed_expense = (number(s["fixed_expense"], "Despesa fixa por unidade")
                         if s.get("fixed_expense") not in (None, "") else ZERO)
        fixed_cents = cents(fixed_expense)
        if cost + fixed_expense + goal < 0:
            raise DomainError("A margem-alvo produziria preço negativo.")
        buyer = rate("buyer_credit") if s.get("buyer_credit") not in (None, "") else None
        cost_cents, goal_cents = cents(cost), cents(goal)

        def quote(operation_cents, fixed_total=None):
            operation = Decimal(operation_cents) / 100
            outside = cents(operation * (multiplier - ONE))
            billed = operation_cents + outside if fixed_total is None else fixed_total
            outside = billed - operation_cents
            invoice = Decimal(billed) / 100
            tax = cents(operation * inside)
            fees = fixed_cents + cents(
                (invoice if basis == "total" else operation) * expense
                + (invoice if cb == "total" else operation) * commission
            )
            margin = operation_cents - cost_cents - tax - fees
            credit_base = operation if regime == "das" else Decimal(outside) / 100
            credit = 0 if test_only else cents(credit_base * buyer) if buyer is not None else None
            return {
                "Valor da operação": operation_cents,
                "IBS e CBS por fora": outside,
                "Total ao cliente": billed,
                "Custo de reposição": cost_cents,
                "Tributos por dentro": tax,
                "Despesas e comissões": fees,
                "Margem por unidade": margin,
                "Crédito estimado do cliente": credit,
                "Custo efetivo do cliente": billed - credit if credit is not None else None,
            }

        keep = quote(cents(current / multiplier), fixed_total=cents(current))
        unit_base = cents((cost + fixed_expense + goal) / divisor)
        preserve = quote(unit_base)
        if preserve["Margem por unidade"] < goal_cents:
            preserve = quote(unit_base + 1)
        if preserve["Margem por unidade"] < goal_cents:
            # At most half a cent each for inside tax, total-based fees and fee rounding.
            upper = (Decimal(cost_cents + fixed_cents + goal_cents) + Decimal("1.5")) / divisor
            preserve = quote(int(upper.to_integral_value(rounding=ROUND_CEILING)))
        note = f"{self.names[sku][0]} · {target} · {origin} · Volume histórico {q} {self.names[sku][1]}."
        if test_only:
            note += PRICING_TEST_NOTE
        return {
            "rows": [
                dict(component=k, keep_cents=v, preserve_cents=preserve[k]) for k, v in keep.items()
            ],
            "note": note,
            "rtc_test_period": test_only,
            **({"rtc_transition": transition_reference(),
                "test_highlight_cents": {
                    "keep": cents(Decimal(keep["Valor da operação"]) / 100 * (stated_multiplier - ONE)),
                    "preserve": cents(Decimal(preserve["Valor da operação"]) / 100 * (stated_multiplier - ONE)),
                }} if test_only else {}),
            "fixed_expense_cents": fixed_cents,
            "impact_cents": (
                cents((keep["Margem por unidade"] - goal_cents) * q / 100) if q > 0 else None
            ),
            "suggested_cents": preserve["Total ao cliente"],
            "premises": s,
            "start": self.f["start"],
            "end": self.f["end"],
        }
