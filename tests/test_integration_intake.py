from copy import deepcopy
from xml.etree.ElementTree import SubElement
import io
import os
from pathlib import Path
import unittest
import zipfile
from tests import test_core as fixtures
from tests.test_postgres_operational import PostgresFixture
from app import intake
from app.assisted_store import BETA


class IntakeTests(unittest.TestCase):
    create_company = fixtures.CoreApiTests.create_company
    activate = fixtures.CoreApiTests.activate
    scope = fixtures.CoreApiTests.scope
    setUp = fixtures.CoreApiTests.setUp
    tearDown = fixtures.CoreApiTests.tearDown

    def test_mixed_receipt_scope_and_replay(self):
        self.a = self.create_company("RECEBE", "123456780001")
        self.activate(self.a["id"])
        token = self.client.post(
            self.scope("/integrations/credentials"),
            json={"scopes": ["assisted:ingest"]},
        ).json()["token"]
        path = "/integrations/v1/companies/{}/batches"
        fixture = Path(__file__).parent / "fixtures"
        xml = (
            (fixture / "nfe_ficticia.xml")
            .read_bytes()
            .replace(b"<tpAmb>2", b"<tpAmb>1")
        )
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as a:
            a.writestr("nota.bin", xml)
            a.writestr("ilegivel.xml", b"<broken")
            a.writestr("livro.bin", (fixture / "sped_ficticio_020.txt").read_bytes())
        opts = dict(
            params={
                "env": BETA,
                "establishment": self.a["tax_id"],
                "filename": "misto.zip",
            },
            headers={"Authorization": "Bearer " + token},
            content=z.getvalue(),
        )
        self.assertEqual(
            self.client.post(path.format(self.b["id"]), **opts).status_code, 401
        )
        url = path.format(self.a["id"])
        response = self.client.post(url, **opts)
        self.assertEqual(response.status_code, 202, response.text)
        key = response.json()["protocol"]
        self.assertEqual(self.client.post(url, **opts).json()["protocol"], key)
        self.assertTrue(intake.process(self.core.db))
        record = self.client.get(url + "/" + key, headers=opts["headers"]).json()
        self.assertEqual(record["state"], "parcial", record)
        self.assertEqual(
            [f["state"] for f in record["files"]],
            ["disponivel", "revisao", "disponivel"],
        )
        panel = self.client.get(
            self.scope("/assisted"), params={"env": BETA, "period": "2026-11"}
        )
        self.assertEqual(panel.status_code, 200, panel.text)
        self.assertEqual(panel.json()["count"], 1)
        self.assertIsNone(panel.json()["totals"]["due"])
        self.assertEqual(self.core.documents(self.a["id"], "2026-11"), [])
        route = self.scope("/assisted/inbox/" + key + "/preview")
        self.assertGreaterEqual(
            self.client.post(
                route, json={"positions": [1], "period": "2026-12"}
            ).status_code,
            400,
        )
        preview = self.client.post(route, json={"positions": [1], "period": "2026-11"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertTrue(preview.json()["can_confirm"], preview.text)
        self.assertEqual(
            preview.json()["id"],
            self.client.post(
                route, json={"positions": [1], "period": "2026-11"}
            ).json()["id"],
        )

        mapping = self.client.post(
            self.scope("/fiscal-import-mappings"),
            json={
                "direction": "incoming",
                "model": "55",
                "source_cfop": "5102",
                "target_cfop": "1102",
                "valid_from": "2026-01-01",
                "valid_to": "",
                "reason": "Mapeamento sintético de teste",
                "responsible": "Teste",
            },
        )
        self.assertLess(mapping.status_code, 300, mapping.text)
        batch = preview.json()
        k = batch["documents"][0]["_selection"]
        opts = {"document_overrides": {k: {"posting_date_confirmed": True}}}
        prepared = self.client.post(
            self.scope(f"/imports/{batch['id']}/posting-preview"), json=opts
        )
        self.assertEqual(prepared.status_code, 200, prepared.text)
        body = opts | {
            "posting_mode": "book",
            "posting_hash": prepared.json()["posting_hash"],
            "preview_hash": batch["preview_hash"],
            "selected": [k],
        }
        result = self.client.post(
            self.scope(f"/imports/{batch['id']}/confirm"), json=body
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["documents_booked"], 1)
        self.assertTrue(
            self.client.post(
                self.scope(f"/imports/{batch['id']}/confirm"), json=body
            ).json()["duplicate"]
        )
        self.assertEqual(
            self.core.documents(self.a["id"], "2026-11")[0]["status"], "booked"
        )

    def test_credential_limited_to_registered_establishment(self):
        cid = self.a["id"]
        base = self.a["tax_id"][:8] + "0002"
        tax = base + fixtures.cnpj_digits(base)
        master = self.core.save_master(
            cid,
            "establishment",
            {"code": "FILIAL", "name": "Filial", "tax_id": tax, "data": {}},
            "Teste",
        )
        response = self.client.post(
            self.scope("/integrations/credentials"),
            json={"scopes": ["assisted:ingest"], "establishment_id": master["id"]},
        )
        self.assertEqual(response.status_code, 201, response.text)
        auth = {"Authorization": "Bearer " + response.json()["token"]}
        url = f"/integrations/v1/companies/{cid}/batches"
        self.assertEqual(
            self.client.get(url + "/binding", headers=auth).json()["establishment"], tax
        )
        opts = {"env": BETA, "filename": "nota.xml", "establishment": self.a["tax_id"]}
        xml = (
            (Path(__file__).parent / "fixtures/nfe_ficticia.xml")
            .read_bytes()
            .replace(b"12345678000195", tax.encode())
            .replace(b"<tpAmb>2", b"<tpAmb>1")
        )
        self.assertEqual(
            self.client.post(url, headers=auth, params=opts, content=xml).status_code,
            403,
        )
        opts["establishment"] = tax
        result = self.client.post(url, headers=auth, params=opts, content=xml)
        self.assertEqual(result.status_code, 202, result.text)
        intake.process(self.core.db)
        key = result.json()["protocol"]
        result = self.client.post(
            self.scope("/assisted/inbox/" + key + "/preview"),
            json={"period": "2026-11", "positions": [1]},
        )
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(
            result.json()["documents"][0]["establishment_id"], master["id"]
        )
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE masters SET active=0 WHERE id=?", (master["id"],))
        self.assertEqual(
            self.client.post(url, headers=auth, params=opts, content=xml).status_code,
            403,
        )

    def test_event_before_recipient_xml_and_closed_period(self):
        self.a = self.create_company("EVENTO", "123456780001")
        cid = self.a["id"]
        self.activate(cid)
        xml = (
            (Path(__file__).parent / "fixtures/nfe_ficticia.xml")
            .read_bytes()
            .replace(b"<tpAmb>2", b"<tpAmb>1")
        )
        import re

        key = re.search(b"<chNFe>([0-9]+)", xml)[1].decode()
        event = f'<procEventoNFe versao="1.00" xmlns="http://www.portalfiscal.inf.br/nfe"><retEvento><infEvento><tpAmb>1</tpAmb><tpEvento>110111</tpEvento><cStat>135</cStat><chNFe>{key}</chNFe><nProt>123</nProt><dhRegEvento>2026-11-10T00:00:00Z</dhRegEvento></infEvento></retEvento></procEventoNFe>'.encode()

        def ingest(raw, source_env=BETA, origin="ERP"):
            with self.core.db.transaction() as c:
                result = intake.receive(
                    c, cid, "fixture", self.a["tax_id"], source_env, origin, "x.xml", raw
                )
            intake.process(self.core.db)
            return result["protocol"]

        ev = ingest(event, "documental", "Agente")
        with self.core.db.read() as c:
            self.assertEqual(
                intake.status(c, cid, ev)["files"][0]["state"], "aguardando_xml"
            )
        doc = ingest(xml)
        with self.core.db.read() as c:
            self.assertEqual(intake.status(c, cid, ev)["files"][0]["state"], "evento")
        p = self.client.post(
            self.scope(f"/assisted/inbox/{doc}/preview"),
            json={"positions": [1], "period": "2026-11"},
        )
        self.assertEqual(p.status_code, 409, p.text)
        self.assertEqual(
            self.client.post(
                self.scope("/periods/close"),
                json={
                    "period": "2026-11",
                    "module": "fiscal",
                    "reason": "Fechamento para teste",
                },
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                self.scope(f"/assisted/inbox/{doc}/preview"),
                json={"positions": [1], "period": "2026-11"},
            ).json()["code"],
            "period_closed",
        )

    def test_registered_txt_and_isolated_rules(self):
        import json
        from app.intake_rules import evaluate
        from app.intake_txt import FIELDS
        from app.importers import _xml_tree

        cid = self.a["id"]
        other = self.b["id"]
        spec = {
            "signature": "VENDAS",
            "version": "1",
            "delimiter": ";",
            "columns": {k: k for k in FIELDS},
        }
        self.assertEqual(
            self.client.post(
                self.scope("/assisted/parameters/layouts"), json=spec
            ).status_code,
            200,
        )
        raw = (
            f"ESCRITURA|VENDAS|1|{self.a['tax_id']}\n"
            + ";".join(FIELDS)
            + "\noutgoing;55;01;001;2026-11-03;Cliente;12345678000195;5102;100.00\n"
        ).encode()
        with self.core.db.transaction() as c:
            proto = intake.receive(
                c, cid, "fixture", self.a["tax_id"], BETA, "ERP", "dados.bin", raw
            )["protocol"]
        intake.process(self.core.db)
        preview = self.client.post(
            self.scope(f"/assisted/inbox/{proto}/preview"),
            json={"positions": [1], "period": "2026-11"},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertTrue(preview.json()["can_confirm"], preview.text)
        posted = self.client.post(
            self.scope("/imports/" + str(preview.json()["id"]) + "/confirm"),
            json={"preview_hash": preview.json()["preview_hash"]},
        )
        self.assertEqual(posted.status_code, 200, posted.text)
        self.assertEqual(len(self.core.documents(cid, "2026-11")), 1)
        self.assertEqual(self.core.documents(other, "2026-11"), [])
        replay = self.client.post(
            self.scope("/imports/" + str(preview.json()["id"]) + "/confirm"),
            json={"preview_hash": preview.json()["preview_hash"]},
        )
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["duplicate"])
        rule = dict(
            name="Exceção",
            tax="CBS",
            rate="9",
            valid_from="2026-01-01",
            status="validated",
            source="Fixture",
            responsible="Teste",
        )
        self.core.save_rule(cid, rule, "Teste")
        xml = _xml_tree(
            b"<NFe><infNFe><ide><mod>55</mod><dhEmi>2026-11-01</dhEmi></ide><det nItem='1'><imposto><IBSCBS><gIBSCBS><vBC>100</vBC></gIBSCBS></IBSCBS></imposto></det></infNFe></NFe>"
        )
        with self.core.db.transaction() as c:
            a = evaluate(c, cid, BETA, "fixture", xml, "emitido")
            b = evaluate(c, other, BETA, "fixture", xml, "emitido")
            self.assertEqual(a[0]["amount"], 900)
            self.assertIsNone(b[0]["amount"])
            rid = a[0]["rule"]
            differentiated = deepcopy(xml)
            regular_group = differentiated.find(".//gIBSCBS")
            SubElement(SubElement(regular_group, "gCBS"), "gDif")
            held = evaluate(c, cid, BETA, "fixture-diferimento", differentiated, "emitido")
            self.assertIsNone(held[0]["amount"])
            self.assertIn("gDif", held[0]["reason"])
        template = self.core.create_template(
            dict(source_company_id=cid, name="Padrão", description="", rule_ids=[rid]),
            "Teste",
        )
        created = self.client.post(
            self.scope("/assisted/parameters/models"),
            json=dict(
                template_id=template["id"],
                family="Comércio",
                start_date="2026-01-01",
                model="55",
            ),
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.activate(other)
        assigned = self.client.post(
            self.scope("/assisted/parameters/assignments", other),
            json=created.json() | {"start_date": "2026-01-01"},
        )
        self.assertEqual(assigned.status_code, 200, assigned.text)
        with self.core.db.transaction() as c:
            prior = evaluate(c, other, BETA, "previous", xml, "emitido")
            self.assertEqual(prior[0]["origin"], "modelo")
        self.core.save_rule(other, rule | {"rate": "5"}, "Teste")
        with self.core.db.transaction() as c:
            self.assertEqual(
                evaluate(c, other, BETA, "previous", xml, "emitido"), prior
            )
            self.assertEqual(
                evaluate(c, other, BETA, "new", xml, "emitido")[0]["amount"], 500
            )
            self.assertEqual(
                evaluate(c, cid, BETA, "fixture", xml, "emitido")[0]["amount"], 900
            )


@unittest.skipUnless(
    os.environ.get("ESCRITURA_POSTGRES_TEST_DSN"), "Requires PostgreSQL 17"
)
class PostgresIntakeTests(PostgresFixture, IntakeTests):
    pass
