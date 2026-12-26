"""Resolve a pricing suggestion from the active books and dated assumptions."""

from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from .core import DomainError, digest, money, period
from .product_analysis import Analysis, SALES, total, PRICING_TEST_NOTE
from .product_analysis_data import ZERO, cents, month_end

LABELS = {
    "current_price": "Preço de referência",
    "unit_cost": "Custo de reposição",
    "target_margin": "Margem-alvo por unidade",
    "regime": "Regime projetado",
    "inside": "Tributos por dentro / DAS",
    "ibs": "IBS por fora",
    "cbs": "CBS por fora",
    "taxable": "Parcela tributável",
    "expense": "Despesas variáveis",
    "fixed_expense": "Despesa fixa por unidade",
    "commission": "Comissão",
    "basis": "Base das despesas",
    "commission_basis": "Base da comissão",
    "buyer_credit": "Crédito do adquirente",
}


def as_input(value):
    if isinstance(value, Decimal):
        return format(value.quantize(Decimal(".00000001"), rounding=ROUND_HALF_UP).normalize(), "f")
    return str(value)


class AutomaticPricing:
    def __init__(self, conn, cid, filters, target):
        self.target = period(target)
        if self.target <= filters["end"]:
            raise DomainError("A competência projetada deve ser posterior ao histórico.")
        self.analysis = Analysis(conn, cid, filters, pricing=True)
        self.suppliers = defaultdict(list)
        for (sku, supplier), purchase in self.analysis.replacement_purchases.items():
            if supplier:
                self.suppliers[sku].append(
                    {"id": supplier, "name": purchase["partner_name"] or supplier,
                     "date": purchase["date"],
                     "gross_cents": cents(purchase["amount"] / purchase["qty"]),
                     "net_cents": cents(purchase["purchase"] / purchase["qty"]) if purchase["purchase"] is not None else None,
                     "credit_cents": cents(purchase["amount"] / purchase["qty"]) - cents(purchase["purchase"] / purchase["qty"]) if purchase["purchase"] is not None else None}
                )
        self.profiles = {}
        for record in self.analysis.rules.values():
            if record["kind"] == "pricing" and record["from"] <= self.target:
                key = str(record["master_id"])
                if key not in self.profiles or self.profiles[key]["from"] < record["from"]:
                    self.profiles[key] = record
        self.rates = defaultdict(list)
        for r in conn.execute(
            """SELECT * FROM rules WHERE company_id=? AND active=1 AND status='validated'
               AND superseded_by IS NULL AND direction IN ('both','outgoing')
               AND valid_from<=? AND (valid_to='' OR valid_to>=?)""",
            (cid, month_end(self.target), self.target + "-01"),
        ):
            tax = r["tax"].strip().lower()
            if tax in ("ibs", "cbs") and (
                not r["regime"] or r["regime"] == self.analysis.company["regime"]
            ):
                self.rates[tax].append(dict(r))

    def validated_rates(self, ncm, cfops):
        # Project only validated rules applicable to every observed sale. A mixed rate,
        # a locality restriction or an ambiguous overlap requires a scenario profile.
        for tax, rules in self.rates.items():
            matching = [r for r in rules if not ncm or not r["ncm"] or r["ncm"] == ncm]
            by_operation = [
                [r for r in matching if not cfop or not r["cfop"] or r["cfop"] == cfop]
                for cfop in cfops or {""}
            ]
            if all(
                len(group) == 1
                and (not group[0]["ncm"] or ncm)
                and (not group[0]["cfop"] or cfops)
                and not group[0]["state"]
                and not group[0]["municipality"]
                and group[0]["valid_from"] <= self.target + "-01"
                and (not group[0]["valid_to"] or group[0]["valid_to"] >= month_end(self.target))
                for group in by_operation
            ):
                rates = {Decimal(group[0]["rate"]) for group in by_operation}
                if len(rates) == 1:
                    refs = sorted({str(group[0]["id"]) for group in by_operation})
                    yield tax, rates.pop(), "Regra fiscal conferida · " + ", ".join(refs)

    def resolve(self, sku, supplier=""):
        a = self.analysis
        if sku not in a.selected:
            raise DomainError("Selecione um produto do recorte.")
        if supplier and not a.replacement_purchases.get((sku, supplier)):
            raise DomainError("Fornecedor sem compra vinculada ao produto no recorte.")
        ins = {"sku": sku, "target": self.target, "supplier": supplier}
        sources = {}
        problems = []

        def apply(key, value, origin):
            if value not in (None, ""):
                ins[key] = as_input(value)
                sources[key] = origin

        master = a.catalog.get(int(sku), {}) if sku.isdecimal() else {}
        data = master.get("data", {})
        sales = [e for e in a.current_by_sku[sku] if e["event"] in SALES]
        quantity = sum((e["sales_qty"] for e in sales), ZERO)
        revenue = sum((e["revenue"] for e in sales), ZERO)
        if quantity > 0 and revenue > 0:
            apply("current_price", revenue / quantity, "Venda média após devoluções no período")
        elif data.get("price"):
            try:
                listed_price = money(data["price"], positive=True)
            except DomainError:
                problems.append("Preço de referência inválido no cadastro do produto.")
            else:
                apply(
                    "current_price",
                    Decimal(listed_price) / 100,
                    "Preço de referência do cadastro atual",
                )

        last = a.replacement_purchases.get((sku, supplier))
        purchase = None
        policy = a.policy(sku, self.target)
        if a.names[sku][2] and policy.get("service_cost") is not None:
            apply(
                "unit_cost", policy["service_cost"], "Custo direto do serviço pela premissa vigente"
            )
        elif last:
            day = date.fromisoformat(last["date"]).strftime("%d/%m/%Y")
            origin = f"Compra {last['document']} de {day} · {last['partner_name']}"
            purchase = {"origin": origin, "gross_cents": cents(last["amount"] / last["qty"])}
            if last["purchase"] is not None:
                apply("unit_cost", last["purchase"] / last["qty"], origin)
            else:
                problems.append("Falta confirmar o crédito recuperável da última compra.")
        elif not a.names[sku][2]:
            stock = a.stock[sku]
            balance = total(s["balance"] for s in stock)
            value = total(s["value"] for s in stock)
            if (
                not supplier
                and not a.f["suppliers"]
                and a.cut == a.end
                and balance
                and balance > 0
                and value is not None
            ):
                apply(
                    "unit_cost",
                    value / balance,
                    "Referência estimada pelo custo médio do estoque no fim do período",
                )
            else:
                problems.append(
                    "Sem compra vinculada ao produto e fornecedor até o fim do histórico."
                )

        if a.company["regime"] in ("lucro_real", "lucro_presumido"):
            apply("regime", "regular", "Regime do cadastro da empresa")
        for tax, rate, origin in self.validated_rates(data.get("ncm"), {e["cfop"] for e in sales}):
            apply(tax, rate, origin)

        # One corporate profile per effective date, with optional product exceptions.
        margin_rate = None
        for key in ("0", sku):
            profile = self.profiles.get(key, {})
            if not profile:
                continue
            origin = "Premissa da empresa" if key == "0" else "Premissa do produto"
            if (
                profile.get("regime")
                and ins.get("regime")
                and (ins["regime"] == "das") != (profile["regime"] == "das")
            ):
                for field in ("inside", "buyer_credit", "taxable", "ibs", "cbs"):
                    ins.pop(field, None)
                    sources.pop(field, None)
            origin += " vigente desde " + "/".join(reversed(profile["from"].split("-")))
            for field in LABELS:
                if field in profile:
                    apply(field, profile[field], origin)
            if profile.get("margin_pct") is not None:
                margin_rate = (Decimal(profile["margin_pct"]), origin)
        if ins.get("regime") == "das":
            for k in ("ibs", "cbs"):
                apply(k, "0", "Cenário integral no DAS")
        if "taxable" in ins and not Decimal(ins["taxable"]):
            for field in ("ibs", "cbs"):
                if field not in ins:
                    apply(field, "0", "Parcela tributável zero na premissa vigente")
        if all(ins.get(k) is not None and Decimal(ins[k]) == 0 for k in ("ibs", "cbs")):
            apply("taxable", "0", "Sem incidência projetada por fora")

        def observed(field):
            if not sales or revenue <= 0:
                return None
            return total(
                None if e[field] is None else e[field] * (-1 if e["event"] == "sale_return" else 1)
                for e in sales
            )

        tax = observed("tax")
        fees = observed("expense")
        if "inside" not in ins and self.target[:4] == a.f["end"][:4]:
            if policy.get("tax_rate") is not None:
                apply("inside", policy["tax_rate"], "Projeção pela premissa histórica vigente")
            elif tax is not None and 0 <= tax <= revenue:
                apply("inside", tax * 100 / revenue, "Projeção pela carga observada nas vendas")
        if "expense" not in ins and Decimal(ins.get("commission", "0")) == 0 and Decimal(ins.get("fixed_expense", "0")) == 0:
            source = "Despesas variáveis consolidadas da premissa histórica"
            rate = policy.get("expense_rate")
            if rate is None and fees is not None and 0 <= fees <= revenue:
                rate, source = fees * 100 / revenue, "Despesas variáveis consolidadas das vendas"
            if rate is not None:
                apply("expense", rate, source)
                apply("commission", "0", "Sem acréscimo ao percentual consolidado de despesas")
                if "basis" not in ins:
                    apply("basis", "total", "Despesas históricas sobre o preço ao cliente")
        for rate_key, base_key in (("expense", "basis"), ("commission", "commission_basis")):
            if base_key not in ins and ins.get(rate_key) is not None and not Decimal(ins[rate_key]):
                apply(base_key, "operation", "Percentual zero na projeção")

        margins = total(e["margin"] for e in sales)
        if margin_rate and "current_price" in ins:
            apply(
                "target_margin",
                Decimal(ins["current_price"]) * margin_rate[0] / 100,
                margin_rate[1],
            )
        elif quantity > 0 and margins is not None:
            apply("target_margin", margins / quantity, "Margem histórica por unidade vendida")
        elif quantity > 0 and tax is not None and fees is not None and "unit_cost" in ins:
            # Changing the replacement supplier must not also change the margin benchmark.
            baseline = a.replacement_purchases.get((sku, ""))
            base_cost = Decimal(ins["unit_cost"])
            if supplier and baseline and baseline["purchase"] is not None:
                base_cost = baseline["purchase"] / baseline["qty"]
            goal = (revenue - tax - fees) / quantity - base_cost
            apply("target_margin", goal, "Margem de referência estimada ao custo de reposição")

        missing = [label for k, label in LABELS.items() if k not in ins and k not in ("buyer_credit", "fixed_expense")]
        result = None
        if not missing:
            try:
                result = a.projection(ins)
            except DomainError as exc:
                problems.append(exc.detail)
        if result:
            result["note"] = (
                f"{a.names[sku][0]} · {self.target} · {sources['unit_cost']} · {sources['target_margin']}."
                + (PRICING_TEST_NOTE if result["rtc_test_period"] else "")
            )
            result["sources"] = sources
            result["mode"] = "automatic"
            result["preview_hash"] = digest(result)
        return {
            "sku": sku,
            "code": a.codes[sku],
            "suppliers": self.suppliers[sku],
            "suggested_cents": result["suggested_cents"] if result else None,
            "name": a.names[sku][0],
            "unit": a.names[sku][1],
            "inputs": ins,
            "sources": sources,
            "missing": missing,
            "problems": problems,
            "purchase": purchase,
            "result": result,
            "sold": format(quantity, "f"),
        }
