"""Integração do painel, isolamento, reprocessamento e sincronização com transporte simulado."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_core as fixtures
from app.assisted_store import BETA, PILOT
from app.assisted_sync import step
from tests.fixtures.assisted_v2 import FIRST, PERIOD, SECOND, seed_assisted_v2

FIXTURES = Path(__file__).parent / "fixtures" / "cbs_returns"


class AssistedTests(unittest.TestCase):
    create_company = fixtures.CoreApiTests.create_company
    activate = fixtures.CoreApiTests.activate
    scope = fixtures.CoreApiTests.scope
    setUp = fixtures.CoreApiTests.setUp
    tearDown = fixtures.CoreApiTests.tearDown

    def numeric_company(self):
        self.a = self.create_company("RTCTEST", "123456780001")
        self.activate(self.a["id"])

    def file(self, kind, raw, env=BETA, expected=200):
        r = self.client.post(
            self.scope("/assisted/files"),
            params={"env": env, "kind": kind},
            files={"file": ("retorno", raw)},
        )
        self.assertEqual(expected, r.status_code, r.text)
        return r.json()

    def dashboard(self, source="api", env=BETA):
        r = self.client.get(
            self.scope("/assisted"),
            params={"env": env, "period": "2026-11", "source": source},
        )
        self.assertEqual(200, r.status_code, r.text)
        return r.json()

    def xml(self):
        self.key = json.loads((FIXTURES / "debito.json").read_bytes())["apuracao"][0][
            "debitos"
        ][0]["chave"]
        return f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe Id="NFe{self.key}">
        <ide><dhEmi>2026-11-01T09:00:00-03:00</dhEmi><tpAmb>1</tpAmb><mod>55</mod><nNF>1</nNF></ide>
        <emit><CNPJ>{self.a["tax_id"]}</CNPJ></emit><total><IBSCBSTot><gIBS><vIBS>2.00</vIBS></gIBS>
        <gCBS><vCBS>30.00</vCBS></gCBS></IBSCBSTot></total></infNFe></NFe><protNFe><infProt>
        <tpAmb>1</tpAmb><cStat>100</cStat><nProt>135260000000001</nProt><chNFe>{self.key}</chNFe></infProt></protNFe></nfeProc>""".encode()

    def test_overview_scope_priority_values_and_direction_match_all_pages(self):
        self.numeric_company()
        with self.core.db.transaction() as conn:
            seed_assisted_v2(conn, self.a["id"], self.b["id"])

        def get(cid=self.a["id"], **params):
            response = self.client.get(self.scope("/assisted", cid), params={
                "env": BETA, "period": PERIOD, "overview": True, **params,
            })
            self.assertEqual(200, response.status_code, response.text)
            return response.json()

        result = get()
        self.assertEqual(61, result["totals"]["documents"])
        self.assertEqual([], result["rows"])
        self.assertEqual(result["count"], sum(item["count"] for item in result["distribution"]))
        self.assertEqual([FIRST, SECOND], [item["doc"] for item in result["priorities"][:2]])
        self.assertEqual("Aguardando CBS", result["priorities"][2]["status"])
        totals = result["totals"]
        self.assertEqual(0, totals["payments"])
        self.assertEqual(1, totals["payment_returns"])
        self.assertIsNone(totals["due"])
        self.assertEqual(1, totals["debit_returns"])
        self.assertIsNone(totals["collections"])
        self.assertEqual(0, totals["collection_returns"])
        for item in result["distribution"]:
            filters = {"direction": item["direction"] or "indefinido", "status": item["status"]}
            first = get(**filters, overview=False)
            second = get(**filters, overview=False, page=2)
            self.assertEqual(item["count"], first["count"])
            self.assertEqual(item["count"], len(first["rows"]) + len(second["rows"]))
        self.assertEqual(62, get(source="all")["count"])
        self.assertEqual(59, get(channel="adn")["count"])
        self.assertEqual(0, get(channel="client")["count"])
        self.assertEqual(0, get(period="2026-10")["count"])
        self.assertEqual("9001", get(env=PILOT, overview=False)["rows"][0]["number"])
        self.assertEqual("8001", get(cid=self.b["id"], overview=False)["rows"][0]["number"])

    def test_unbooked_duplicate_return_history_and_cancellation(self):
        self.numeric_company()
        raw = self.xml()
        self.assertEqual(self.file("xml", raw), self.file("xml", raw))
        self.assertEqual(3000, self.dashboard()["totals"]["xml_issued"])
        self.assertEqual([], self.core.documents(self.a["id"], "2026-11"))
        self.file("xml", raw, PILOT, 422)
        self.assertEqual([], self.dashboard(env=PILOT)["rows"])
        doc = json.loads((FIXTURES / "debito.json").read_bytes())
        original = self.file("debito", json.dumps(doc))
        self.assertIsNone(self.dashboard()["totals"]["due"])
        self.assertEqual(
            "Valores coincidentes", self.dashboard("all")["rows"][0]["status"]
        )
        row = doc["apuracao"][0]["debitos"][0]
        row.update(
            atualizacao="2026-11-22T12:00:00Z", cbs={"apurado": 29, "saldoDevedor": 2}
        )
        self.file("debito", json.dumps(doc))
        self.assertEqual(200, self.dashboard("all")["totals"]["due"])
        self.assertEqual(1, self.dashboard("all")["totals"]["differences"])
        row["cbs"]["saldoDevedor"] = 3
        self.file("debito", json.dumps(doc))
        self.assertIsNone(self.dashboard("all")["totals"]["due"])
        cancel = f"""<procEventoNFe xmlns="http://www.portalfiscal.inf.br/nfe"><retEvento><infEvento>
          <tpAmb>1</tpAmb><tpEvento>110111</tpEvento><cStat>135</cStat><chNFe>{self.key}</chNFe>
          <dhRegEvento>2026-12-01T00:01:00Z</dhRegEvento><nProt>1</nProt></infEvento></retEvento></procEventoNFe>"""
        self.file("xml", cancel)
        self.assertIsNone(self.dashboard()["totals"]["xml_issued"])
        self.assertEqual(
            self.client.get(
                self.scope(
                    "/assisted/files/" + str(original["id"]) + "/original", self.b["id"]
                )
            ).status_code,
            404,
        )

    def test_ibs_split_replay_and_conflict(self):
        op = {
            "ID": 9,
            "CHAVE_ACESSO": "1" * 44,
            "CNPJ_FORNECEDOR": self.a["tax_id"],
            "CNPJ_ADQUIRENTE": "99999999",
        }
        from app.assisted_store import IBS_FIELDS

        def snapshot(i, n):
            m = dict.fromkeys(IBS_FIELDS, 0)
            m.update(
                ID=i, MOV="Débito", DTH_LANCTO="2026-11-01 10:00:00", DEBITO_EM_ABERTO=n
            )
            return json.dumps(
                {
                    "header": {
                        "nomearquivo": f"parte{i}.json",
                        "parametrosgeracao": {"qtdoperacoes": 1},
                        "operacoes": [op | {"extrato_cc": {"lista": [m]}}],
                    }
                }
            )

        self.file("ibs", snapshot(2, -2))
        self.file("ibs", snapshot(1, 10))
        self.file("ibs", snapshot(2, -2))
        self.assertEqual(800, self.dashboard("all")["totals"]["ibs_change"])
        self.file("ibs", snapshot(1, 11))
        self.assertIsNone(self.dashboard("all")["totals"]["ibs_change"])

    def test_incremental_request_restart_download_and_quota(self):
        self.numeric_company()
        p = {
            "api_url": "https://api.receitafederal.gov.br/apuracao-cbs/v2",
            "token_url": "https://api.receitafederal.gov.br/token",
            "client_id": "test",
            "client_secret": "test",
            "consumer": "98765432000190",
            "download_hosts": ["storage.example"],
        }
        calls = []

        def remote(url, method="GET", data=None, headers=None, raw=False):
            calls.append((url, headers))
            if url.endswith("/token"):
                return {"access_token": "teste"}
            if "/debitos/" in url:
                return {"tiqueteSolicitacao": "SYNTHETIC-TICKET"}
            if "/situacao/" in url:
                return {"situacao": "CONCLUIDA"}
            if "/download/" in url:
                return {"urlAssinada": "https://storage.example/temporario"}
            self.assertIsNone(headers)
            return (FIXTURES / "debito.json").read_bytes()

        def enqueue():
            return self.client.post(
                self.scope("/assisted/requests"), json={"env": BETA, "kind": "debito"}
            )

        with (
            patch("app.assisted_sync.profile", return_value=p),
            patch("app.assisted_sync.fetch", side_effect=remote),
        ):
            self.assertEqual(enqueue().json(), enqueue().json())
            self.assertTrue(step(self.core.db))
            with self.core.db.transaction() as c:
                c.execute("UPDATE rtc_requests SET next_try=0")
            self.assertTrue(step(self.core.db))
            dashboard = self.dashboard()
            self.assertEqual(400, dashboard["totals"]["due"])
            completed = dashboard["jobs"][0]
            self.assertEqual("SYNTHETIC-TICKET", completed["ticket"])
            self.assertEqual(dashboard["last"], completed["last_return"])
            self.assertIsNotNone(completed["last_return"])
            for i in range(3):
                self.assertEqual(200, enqueue().status_code)
                with self.core.db.transaction() as c:
                    c.execute("UPDATE rtc_requests SET state='erro' WHERE state='fila'")
            self.assertEqual(429, enqueue().status_code)
        self.assertEqual(1, sum("/debitos/" in url for url, _ in calls))

    def test_service_token_writes_only_bound_company(self):
        raw = self.xml()
        res = self.client.post(
            self.scope("/integrations/credentials"),
            json={"scopes": ["assisted:ingest"]},
        )
        self.assertIn("token", res.json(), res.text)
        route = "/integrations/v1/companies/{}/assisted/xml"
        with TestClient(self.app) as client:
            opts = dict(
                params={"env": BETA},
                content=raw,
                headers={"authorization": "Bearer " + res.json()["token"]},
            )
            self.assertEqual(
                401, client.post(route.format(self.b["id"]), **opts).status_code
            )
            r = client.post(route.format(self.a["id"]), **opts)
            self.assertEqual(200, r.status_code, r.text)
        self.assertEqual(1, self.dashboard()["count"])

    def test_company_vault_secret_and_scheduled_round(self):
        self.numeric_company()
        from app.assisted_sync import schedule

        url = self.scope("/assisted/settings") + "?env=" + BETA
        with (
            tempfile.TemporaryDirectory() as vault,
            patch.dict("os.environ", ESCRITURA_RECEPTION_VAULT_DIR=vault),
        ):
            form = {
                "version": 0,
                "interval": 12,
                "consumer": "12345678000195",
                "client_id": "synthetic-id",
                "client_secret": "synthetic-private-value",
                "download_hosts": ["storage.example"],
            }
            r = self.client.put(url, json=form)
            self.assertEqual(200, r.status_code, r.text)
            self.assertNotIn("synthetic-private-value", r.text)
            self.assertNotIn("client_id", self.client.get(url).json())
            schedule(self.core.db)
            schedule(self.core.db)
            self.assertEqual(2, len(self.dashboard()["jobs"]))
            with self.core.db.read() as c:
                self.assertNotIn(
                    b"synthetic-private-value",
                    c.execute("select secret from rtc_profiles").fetchone()[0],
                )

    def test_payment_and_ibs_verified_notifications(self):
        self.numeric_company()
        content = {
            "ni": "12345678",
            "niConsumidor": "12345678000195",
            "tiqueteSolicitacao": "M",
            "geradoEm": "2026-11-10T12:00:00Z",
            "apuracao": [
                {
                    "dataArrecadacao": "2026-11-10",
                    "pagamentos": [
                        {
                            "numeroDARF": "2" * 17,
                            "tipo": 2,
                            "niContribuinte": "12345678000195",
                            "composicao": [
                                {
                                    "sequencial": 1,
                                    "pa": "11/2026",
                                    "vencimento": "2026-11-10",
                                    "principal": 5.01,
                                    "multa": 0,
                                    "juros": 0,
                                    "total": 5.01,
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        self.file("pagamento", json.dumps(content))
        self.assertEqual(501, self.dashboard("all")["totals"]["payments"])
        from app.assisted_ibs import step as next_part
        from app.assisted_store import IBS_FIELDS

        profile = {
            "client_id": "test",
            "client_secret": "test",
            "token_contrib": "x" * 32,
            "tax_id": self.a["tax_id"],
            "download_template": "https://storage.example/{idArq}",
        }
        envelope = {
            "cnpj": self.a["tax_id"],
            "idSolic": 23,
            "sitSolic": "GERADA",
            "qtdArqVincul": 2,
            "arquivos": [{"idArq": n, "nomeArq": f"{n}.json"} for n in [1, 2]],
        }

        def archive(url, **kwargs):
            part = int(url.split("/")[-1])
            movement = dict.fromkeys(IBS_FIELDS, 0) | dict(
                ID=part, MOV="Movimento", DTH_LANCTO="2026-11-10", DEBITO_EM_ABERTO=part
            )
            return json.dumps(
                {
                    "header": {
                        "nomearquivo": f"{part}.json",
                        "parametrosgeracao": {"qtdoperacoes": 1},
                        "operacoes": [
                            {
                                "ID": 100,
                                "CHAVE_ACESSO": "2" * 44,
                                "CNPJ_FORNECEDOR": self.a["tax_id"],
                                "CNPJ_ADQUIRENTE": "99999999",
                                "extrato_cc": {"lista": [movement]},
                            }
                        ],
                    }
                }
            ).encode()

        url = f"/integrations/v1/companies/{self.a['id']}/assisted/ibs/{BETA}"
        with (
            patch("app.assisted_ibs.profile", return_value=profile),
            patch("app.assisted_ibs.fetch", side_effect=archive),
        ):
            self.assertEqual(401, self.client.post(url, json=envelope).status_code)
            self.assertEqual(
                200,
                self.client.post(
                    url, json=envelope, headers={"tokenContrib": "x" * 32}
                ).status_code,
            )
            next_part(self.core.db)
            self.assertIsNone(self.dashboard()["totals"]["ibs_change"])
            next_part(self.core.db)
            self.assertEqual(300, self.dashboard()["totals"]["ibs_change"])

    def test_existing_receipt_projects_once_and_creates_no_book(self):
        from app.assisted_receipts import backfill
        from app.core import pack, now, digest
        from app.file_store import store_file
        from app.reception_service import RUN_SCOPE
        from test_reception import response

        raw = response([("1", "procNFe_v4.00.xsd", self.xml())], environment="1")
        cid = self.a["id"]
        with self.core.db.transaction() as conn:
            fid = store_file(
                self.core.db, conn, cid, 2026, "originals", "recepcao.xml", raw, "teste"
            )
            result = dict(
                state="received",
                provider="nfe_distribution",
                environment="production",
                file_id=fid,
                entries=[{"nsu": "1"}],
            )
            conn.execute(
                "INSERT INTO operations VALUES(?,?,?,?,?,?)",
                (cid, RUN_SCOPE, "test", digest(raw), pack(result), now()),
            )
        self.assertTrue(backfill(self.core.db))
        self.assertFalse(backfill(self.core.db))
        self.assertEqual(3000, self.dashboard()["totals"]["xml_issued"])
        self.assertEqual([], self.core.documents(cid, "2026-11"))
