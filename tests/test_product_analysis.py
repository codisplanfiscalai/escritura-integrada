"""From the real booking endpoints to the two sales/purchase grids and report files."""

import io
import unittest
from uuid import uuid4

from openpyxl import load_workbook
from pypdf import PdfReader

import test_business as base


class ProductAnalysisTests(unittest.TestCase):
    setUp = base.BusinessTests.setUp
    tearDown = base.BusinessTests.tearDown
    create_company = base.BusinessTests.create_company
    scope = base.BusinessTests.scope
    activate = base.BusinessTests.activate
    document = base.BusinessTests.document
    post = base.BusinessTests.post
    reviewed = base.BusinessTests.reviewed
    booking = base.BusinessTests.booking
    journal = base.BusinessTests.journal
    period = {"start": "2026-11", "end": "2026-11"}

    def get(self, tail="", **params):
        res = self.client.get(self.scope("/product-analysis" + tail), params=self.period | params)
        self.assertEqual(200, res.status_code, res.text[:700] if res.status_code != 200 else "")
        return res

    def control(self, kind, status=200, **payload):
        res = self.client.put(
            self.scope("/product-analysis/controls/" + kind),
            json={"reason": "Conferência de teste", **payload},
        )
        self.assertEqual(status, res.status_code, res.text)
        return res.json()

    def product(self, code="XXCC"):
        return self.post(
            "/masters/product",
            {"code": code, "name": "Sapato " + code, "data": {"unit": "PAR"}},
            201,
        )["id"]

    def book(self, no, code, who, day, q, price, cfop="1102", unit="PAR", mid=None):
        direction = "outgoing" if cfop[0] in "567" else "incoming"
        item = dict(
            code=code,
            description="Sapato de teste",
            quantity=str(q),
            total=str(price),
            unit=unit,
            cfop=cfop,
        )
        if mid:
            item["master_id"] = mid
        d = self.reviewed(
            no,
            dict(
                posting_date=day,
                issue_date=day,
                cfop=cfop,
                items=[item],
                total=str(price),
                partner_name=who,
                direction=direction,
            ),
        )
        return self.post(
            f"/documents/{d['id']}/book",
            self.booking(d, key="book-" + no, lines=[], generate_titles=False),
        )["document"]

    def shoe(self):
        sku = self.product()
        self.book("CA", "A-9", "Alfa", "2026-11-01", 2, 100, unit="CX")
        self.book("CB", "B12", "Beta", "2026-11-02", 5, 100)
        self.book("CC", "C6", "Gama", "2026-11-03", 5, 100)
        self.book("SA", "XXCC", "Cliente", "2026-11-04", 4, 140, "5102", mid=sku)
        origins = self.get("/options", kind="origins").json()["rows"]
        for o in origins:
            if o["issuer"] in ["Alfa", "Beta", "Gama"]:
                self.control(
                    "alias", origin=o["id"], master_id=sku, factor="5" if o["unit"] == "CX" else "1"
                )
        self.control(
            "policy",
            master_id=sku,
            **{"from": "2026-01"},
            purchase_credit="0",
            tax_rate="5",
            expense_rate="5",
        )
        return sku

    def test_pricing_dashboard_separates_assortment_from_observed_sales(self):
        idle = self.product("SEMMOVIMENTO")
        empty = self.get().json()
        self.assertEqual([], empty["rows"])
        self.assertEqual([], empty["top_sales"])
        self.assertIsNone(empty["summary"]["sales_cents"])
        self.assertIsNone(empty["summary"]["margin_cents"])
        self.assertTrue(self.get(model="inventory").json()["rows"])
        self.assertFalse(self.get(model="sales").json()["rows"])
        sku = self.shoe()
        partners = self.get("/options", kind="suppliers", products=[str(sku)]).json()["rows"]
        self.assertEqual(["Alfa", "Beta", "Gama"], [p["name"] for p in partners])
        self.assertEqual(
            0, self.get("/options", kind="suppliers", products=[str(idle)]).json()["count"]
        )
        supplied = self.get("/options", kind="products", suppliers=["Beta"]).json()["rows"]
        self.assertEqual([str(sku)], [p["id"] for p in supplied])
        dashboard = self.get(size=1).json()
        self.assertEqual(1, dashboard["count"])
        self.assertEqual(str(sku), dashboard["top_sales"][0]["sku"])
        self.assertEqual(14000, dashboard["top_sales"][0]["sales_cents"])
        self.assertIsNone(dashboard["summary"]["margin_cents"])

    def test_three_suppliers_one_sale_weighted_stock_and_export(self):
        sku = self.shoe()
        r = self.get(model="purchases", products=[str(sku)]).json()
        self.assertEqual(["Alfa", "Beta", "Gama"], [x["supplier"] for x in r["rows"]])
        self.assertEqual([10, 5, 5], [x["quantity"] for x in r["rows"]])
        self.assertEqual(4, r["related"]["rows"][0]["sold"])
        filtered = self.get(model="purchases", suppliers=["Alfa", "Gama"], order="supplier").json()
        self.assertEqual(2, filtered["count"])
        self.assertEqual(14000, filtered["related"]["rows"][0]["sales_cents"])
        self.assertIsNone(self.get().json()["rows"][0]["balance"])
        self.control("opening", date="2026-10-31", master_id=sku, quantity=0, unit_cost=0)
        self.control("coverage", date="2026-11-30", **{"from": "2026-11-01"})
        p = self.get(products=[str(sku)]).json()["rows"][0]
        self.assertEqual(
            (16, 24000, 6000, 6600),
            (p["balance"], p["inventory_cents"], p["cost_cents"], p["margin_cents"]),
        )
        self.assertEqual(700, p["expense_cents"])
        self.assertAlmostEqual(100 * 66 / 140, p["margin_pct"], places=5)
        self.assertAlmostEqual((10 + 15 + 20 + 27 * 16) / 30, p["average_stock"], places=5)
        self.assertAlmostEqual(4 / p["average_stock"], p["turnover"], places=5)
        abc = self.get(model="abcd").json()["rows"]
        self.assertEqual(("A", 100), (abc[0]["class"], abc[0]["share"]))
        margin = self.get(model="margin_curve").json()["rows"][0]
        self.assertEqual(6600, margin["margin_cents"])
        self.assertNotIn("turnover", margin)
        curve_pdf = PdfReader(io.BytesIO(self.get("/reports/margin_curve/pdf").content))
        self.assertIn("Curva ABCD de margem", curve_pdf.pages[0].extract_text())
        annual = self.get(model="summary", start="2026-01", end="2026-12").json()
        self.assertEqual(12, annual["count"])
        self.assertIsNone(annual["rows"][0]["gross_cents"])
        self.assertEqual(
            14, self.get(model="summary", start="2025-12", end="2027-01").json()["count"]
        )
        wb = load_workbook(
            io.BytesIO(self.get("/reports/purchases/xlsx", suppliers=["Alfa", "Gama"]).content)
        )
        header = [c.value for c in wb["Valores em centavos"][1]]
        self.assertEqual(
            [10000, 10000],
            [
                wb["Valores em centavos"].cell(i, header.index("gross_cents") + 1).value
                for i in [2, 3]
            ],
        )
        pdf = PdfReader(io.BytesIO(self.get("/reports/inventory/pdf").content))
        self.assertIn("Sapato XXCC", " ".join(page.extract_text() for page in pdf.pages))
        self.control("count", date="2026-11-30", master_id=sku, quantity=15)
        line = self.get(model="inventory").json()["rows"][0]
        self.assertEqual(-1, line["difference"])
        self.control(
            "adjust", date="2026-11-30", master_id=sku, quantity=12, unit_cost=15, status=400
        )
        self.control("adjust", date="2026-11-30", master_id=sku, quantity=15, unit_cost=15)
        self.assertEqual(22500, self.get(model="inventory").json()["rows"][0]["inventory_cents"])

    def test_automatic_pricing_uses_prior_supplier_purchase_and_rechecks_snapshot(self):
        sku = str(self.shoe())
        # December has sales but no purchases. January's purchase is outside history.
        self.book("VD", "XXCC", "Cliente", "2026-12-05", 2, 120, "5102", mid=int(sku))
        self.post("/exercises", {"module": "fiscal", "year": 2027}, 201)
        self.activate(self.a["id"], "2027-01")
        self.book("EF", "XXCC", "Beta", "2027-01-05", 2, 300, mid=int(sku))
        self.activate(self.a["id"], "2026-12")
        filters = {"start": "2026-12", "end": "2026-12", "suppliers": ["Beta"]}
        args = dict(filters, target="2027-01")
        partial = self.get("/automatic-pricing", **args).json()["rows"][0]
        self.assertEqual(
            ("60", "20"), (partial["inputs"]["current_price"], partial["inputs"]["unit_cost"])
        )
        self.assertIn("Tributos por dentro / DAS", partial["missing"])
        self.assertIsNone(partial["suggested_cents"])
        profile = dict(
            master_id=0,
            **{"from": "2027-01"},
            regime="regular",
            inside="8",
            ibs="1",
            cbs="4",
            taxable="100",
        )
        self.control("pricing", **profile)
        resolved = self.get("/automatic-pricing", **args).json()["rows"][0]
        self.assertEqual([], resolved["missing"])
        self.assertIn("estimada", resolved["sources"]["target_margin"])
        self.assertEqual("34", resolved["inputs"]["target_margin"])
        self.assertEqual(6536, resolved["suggested_cents"])
        self.assertIsNone(resolved["result"]["rows"][-1]["preserve_cents"])
        for key in ("keep_cents", "preserve_cents"):
            values = [r[key] for r in resolved["result"]["rows"]]
            self.assertEqual(values[2], values[0] + values[1])
            self.assertEqual(values[6], values[0] - sum(values[3:6]))
        # Each displayed cent must reconcile even when both parts round upwards.
        fractional = dict(
            resolved["inputs"],
            unit_cost="15",
            target_margin="12.20",
            inside="5",
            ibs="1",
            cbs="4",
            current_price="28",
            buyer_credit="100",
        )
        quote = self.get("/projection", **fractional).json()
        saved_values = [r["preserve_cents"] for r in quote["rows"]]
        self.assertEqual((3031, 152, 3183), tuple(saved_values[:3]))
        self.assertEqual(1220, saved_values[6])
        self.assertEqual(saved_values[-1], saved_values[2] - saved_values[-2])
        self.assertEqual([], self.get("/scenarios").json())
        body = {
            "mode": "automatic",
            "filters": filters,
            "premises": {"sku": sku, "target": args["target"]},
            "preview_hash": resolved["result"]["preview_hash"],
            "request_id": str(uuid4()),
        }
        saved = self.post("/product-analysis/scenarios", body, 201)
        self.control("pricing", **(profile | {"version": 1, "inside": "9"}))
        self.assertEqual(saved, self.post("/product-analysis/scenarios", body, 201))
        self.post("/product-analysis/scenarios", body | {"request_id": str(uuid4())}, 409)
        self.post(
            "/product-analysis/scenarios",
            body | {"premises": body["premises"] | {"unit_cost": "0"}},
            400,
        )
        self.assertEqual(
            200, self.get("/reports/projection/xlsx", scenario=saved["id"]).status_code
        )
        self.activate(self.b["id"])
        other = self.client.get(
            self.scope("/product-analysis/automatic-pricing", self.b["id"]), params=args
        )
        self.assertEqual([], other.json()["rows"])

    def test_automatic_pricing_uses_dated_rules_and_supplier_choice(self):
        sku = str(self.shoe())
        self.control("pricing", master_id=0, **{"from": "2026-12"}, regime="regular", taxable="100")
        for name, rate in (("IBS", "1"), ("CBS", "2")):
            self.post(
                "/rules",
                {
                    "name": name,
                    "tax": name,
                    "rate": rate,
                    "direction": "outgoing",
                    "cfop": "5102",
                    "valid_from": "2026-12-01",
                    "status": "validated",
                    "source": "Teste",
                    "responsible": "Teste",
                },
                201,
            )
        args = dict(target="2026-12", for_sku=sku, supplier="Alfa")
        row = self.get("/automatic-pricing", **args).json()["rows"][0]
        self.assertEqual(
            ("10", "1", "2"), tuple(row["inputs"][k] for k in ("unit_cost", "ibs", "cbs"))
        )
        self.assertEqual("4", row["sold"])
        self.assertEqual(3, len(row["suppliers"]))
        self.assertTrue(row["result"])
        self.control("pricing", master_id=int(sku), **{"from": "2026-12"}, regime="das", inside="5")
        row = self.get("/automatic-pricing", **args).json()["rows"][0]
        self.assertEqual(
            ("0", "0", "0"), tuple(row["inputs"][k] for k in ("ibs", "cbs", "taxable"))
        )
        self.control(
            "pricing", status=400, master_id=0, **{"from": "2026-12"}, regime="das", ibs="5"
        )
        self.assertEqual("10", row["inputs"]["unit_cost"])

    def test_automatic_gtin_and_bonus_do_not_inflate_purchases(self):
        barcode = "4006381333931"
        sku = self.post(
            "/masters/product",
            {"code": "ITEM", "name": "Item interno", "data": {"unit": "UN", "barcode": barcode}},
            201,
        )["id"]

        def booked(no, cfop, barcode_value):
            item = dict(
                code=no,
                description="Item do fornecedor",
                quantity="2",
                total="10",
                unit="UN",
                barcode=barcode_value,
                cfop=cfop,
            )
            d = self.reviewed(
                no,
                {
                    "items": [item],
                    "cfop": cfop,
                    "total": "10",
                    "direction": "incoming",
                    "partner_name": "Fictício",
                },
            )
            self.post(
                f"/documents/{d['id']}/book",
                self.booking(d, key="book-" + no, lines=[], generate_titles=False),
            )

        booked("COMPRA", "1102", barcode)
        booked("BRINDE", "2910", barcode)
        booked("OUTRO", "1102", barcode[:-1] + "2")
        args = dict(products=[str(sku)])
        self.assertEqual(2, self.get(model="purchases", **args).json()["rows"][0]["quantity"])
        events = self.get(model="movements", **args).json()
        self.assertEqual({"Compra", "Outra entrada"}, {r["event"] for r in events["rows"]})
        self.assertEqual(0, events["pending_count"])

    def test_projection_idempotent_snapshot_and_company_scope(self):
        sku = self.shoe()
        premise = dict(
            sku=str(sku),
            supplier="Beta",
            target="2027-01",
            current_price="35",
            target_margin="10",
            inside="0",
            ibs="10",
            cbs="10",
            expense="0",
            commission="0",
            taxable="100",
            basis="total",
            commission_basis="operation",
            regime="regular",
            buyer_credit="100",
        )
        preview = self.get("/projection", **premise).json()
        self.assertEqual(
            (3500, 3600), (preview["rows"][2]["keep_cents"], preview["rows"][2]["preserve_cents"])
        )
        body = dict(
            filters=self.period,
            premises=premise,
            preview_hash=preview["preview_hash"],
            request_id=str(uuid4()),
        )
        saved = self.post("/product-analysis/scenarios", body, 201)
        self.control("policy", master_id=sku, **{"from": "2026-11"}, purchase_credit="50")
        self.assertEqual(saved, self.post("/product-analysis/scenarios", body, 201))
        self.post("/product-analysis/scenarios", body | {"request_id": str(uuid4())}, 409)
        self.post(
            "/product-analysis/scenarios",
            body | {"premises": premise | {"current_price": "33"}},
            409,
        )
        self.assertEqual(200, self.get("/reports/projection/pdf", scenario=saved["id"]).status_code)
        self.activate(self.b["id"])
        self.assertEqual(
            409,
            self.client.get(self.scope("/product-analysis/scenarios/" + saved["id"])).status_code,
        )
        other = self.scope("/product-analysis/scenarios/" + saved["id"], self.b["id"])
        self.assertEqual(404, self.client.get(other).status_code)
        self.assertEqual(
            [], self.client.get(self.scope("/product-analysis/scenarios", self.b["id"])).json()
        )

    def test_returns_coverage_and_conflicting_edits(self):
        sku = self.product()
        self.control("opening", date="2026-10-31", master_id=sku, quantity=10, unit_cost=8)
        self.control(
            "opening", date="2026-10-31", master_id=sku, quantity=15, unit_cost=8, status=409
        )
        self.control("coverage", date="2026-11-15", **{"from": "2026-11-01"})
        self.control(
            "policy",
            master_id=sku,
            **{"from": "2026-11"},
            purchase_credit=0,
            tax_rate=0,
            expense_rate=0,
        )
        self.book("VEN", "XXCC", "Cliente", "2026-11-02", 3, 45, "5102", mid=sku)
        ret = self.book("DEV", "XXCC", "Cliente", "2026-11-03", 1, 15, "1202", mid=sku)
        self.control(
            "evidence",
            document_id=ret["id"],
            document_version=ret["version"],
            position=1,
            return_cost=8,
        )
        november = self.get().json()["rows"][0]
        self.assertEqual(
            (2, 3000, 1600, 1400),
            (
                november["sold"],
                november["sales_cents"],
                november["cost_cents"],
                november["margin_cents"],
            ),
        )
        self.assertIsNone(november["balance"])
        self.assertIsNone(november["turnover"])
        self.assertEqual(
            8, self.get(model="inventory", cut="2026-11-03").json()["rows"][0]["balance"]
        )
        self.assertEqual(
            10, self.get(model="inventory", cut="2026-10-31").json()["rows"][0]["balance"]
        )
        self.assertEqual([], self.get("/documents/" + str(ret["id"]) + "/assisted").json()["rows"])

    def test_confirmed_transfer_preserves_cost_between_stores_and_replay(self):
        from app.core import cnpj_digits

        mid = self.product()
        cnpj = self.a["tax_id"][:8] + "0003"
        filial = self.post(
            "/masters/establishment",
            {
                "code": "FIL",
                "name": "Filial de teste",
                "tax_id": cnpj + cnpj_digits(cnpj),
                "data": {},
            },
            201,
        )["id"]
        for st, q in ((0, 20), (filial, 0)):
            self.control(
                "opening", master_id=mid, store=st, date="2026-10-31", quantity=q, unit_cost=12
            )
            self.control("coverage", store=st, date="2026-11-30", **{"from": "2026-11-01"})
        doc = self.book("TRF", "XXCC", "Filial", "2026-11-04", 4, 80, "5152", mid=mid)
        args = dict(
            document_id=doc["id"],
            position=1,
            document_version=doc["version"],
            date="2026-11-05",
            store=filial,
        )
        self.control("transfer", **args)
        self.control("transfer", status=409, **args)
        consolidated = self.get().json()["rows"][0]
        self.assertEqual(
            (20, 24000, 0),
            (consolidated["balance"], consolidated["inventory_cents"], consolidated["sold"]),
        )
        destination = self.get(model="inventory", store=filial).json()["rows"][0]
        self.assertEqual((4, 4800), (destination["balance"], destination["inventory_cents"]))
        self.assertEqual(
            0,
            self.get(model="inventory", store=filial, cut="2026-11-04").json()["rows"][0][
                "balance"
            ],
        )
        self.assertEqual(
            ["Transferência enviada", "Transferência recebida"],
            [r["event"] for r in self.get(model="movements").json()["rows"]],
        )

    def test_assisted_versions_cancellation_and_independent_permissions(self):
        from fixtures.assisted_v2 import FIRST, seed_assisted_v2
        from test_management import ManagementTests

        mid = self.product()
        doc = self.book("FIRST", "XXCC", "Fornecedor", "2026-11-06", 1, 100, mid=mid)
        cancelled = self.book("CANCEL", "XXCC", "Fornecedor", "2026-11-07", 3, 300, mid=mid)
        with self.core.db.transaction() as conn:
            seed_assisted_v2(conn, self.a["id"], self.b["id"])
            for key, item in ((FIRST, doc), ("1" * 43 + "4", cancelled)):
                conn.execute(
                    "UPDATE documents SET key=? WHERE company_id=? AND id=?",
                    (key, self.a["id"], item["id"]),
                )
        data = self.get("/documents/" + str(doc["id"]) + "/assisted").json()
        self.assertEqual(4962, data["position"]["xml_cbs"])
        self.assertEqual(45932, data["position"]["appropriated"])
        self.assertEqual("Diferença de valor", data["position"]["status"])
        self.assertEqual(1, self.get(model="purchases").json()["rows"][0]["quantity"])
        cid = self.a["id"]
        permission = ManagementTests.permission(self, cid, "fiscal.product_analysis", "read")
        user = ManagementTests.user(self, company_ids=[cid], permissions=[permission])
        c = ManagementTests.login_user(self, user)
        self.addCleanup(c.close)
        ManagementTests.context(self, c, cid)
        path = self.scope("/product-analysis")
        self.assertEqual(200, c.get(path, params=self.period).status_code)
        for tail in (
            "/reports/sales/pdf",
            "/reports/sales/xlsx",
            "/documents/" + str(doc["id"]) + "/assisted",
        ):
            self.assertEqual(403, c.get(path + tail, params=self.period).status_code)
        self.assertEqual(
            403,
            c.get(self.scope("/product-analysis", self.b["id"]), params=self.period).status_code,
        )
        self.assertEqual(403, c.put(path + "/controls/opening", json={}).status_code)

    def test_background_export_is_durable_idempotent_and_matches_query(self):
        from app.product_analysis_exports import process_one
        from app.product_analysis_api import build_export

        key = str(uuid4())
        body = dict(id=key, kind="summary", filters={"start": "2026-01", "end": "2026-12"})
        first = self.post("/product-analysis/exports/xlsx", body, 202)
        self.assertEqual("queued", first["status"])
        self.assertEqual(first, self.post("/product-analysis/exports/xlsx", body, 202))
        self.assertTrue(process_one(self.core, build_export))
        self.assertFalse(process_one(self.core, build_export))
        entries = self.get("/exports/xlsx").json()
        self.assertEqual(["ready"], [e["status"] for e in entries])
        output = self.get("/exports/xlsx/" + key + "/file").content
        self.assertEqual(13, load_workbook(io.BytesIO(output))["Dados"].max_row)
        self.activate(self.b["id"])
        self.assertEqual(
            404,
            self.client.get(
                self.scope("/product-analysis/exports/xlsx/" + key + "/file", self.b["id"])
            ).status_code,
        )
