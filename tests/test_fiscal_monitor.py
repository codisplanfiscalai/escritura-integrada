import io
import json
import unittest
import zipfile
from pathlib import Path

from app import intake
from tests import test_core as fixtures
from tests.test_postgres_operational import DSN, PostgresFixture


class FiscalMonitorTests(unittest.TestCase):
    setUp, tearDown = fixtures.CoreApiTests.setUp, fixtures.CoreApiTests.tearDown
    create_company, activate, scope = (
        fixtures.CoreApiTests.create_company, fixtures.CoreApiTests.activate, fixtures.CoreApiTests.scope,
    )

    def test_manual_capture_receipt_filters_archive_isolation_and_integrity(self):
        company = self.create_company("MONITOR", "123456780001")
        self.activate(company["id"])
        route = self.scope("/fiscal-monitor", company["id"])
        xml = (Path(__file__).parent / "fixtures/nfe_ficticia.xml").read_bytes()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("nfe.xml", xml)
        params = {"target": company["tax_id"], "filename": "notas.zip"}
        def upload():
            return self.client.post(route + "/files", params=params, content=archive.getvalue())
        result = upload()
        self.assertEqual(202, result.status_code, result.text)
        key = result.json()["protocol"]
        self.assertEqual(key, upload().json()["protocol"])
        self.assertTrue(intake.process(self.core.db))
        listing = self.client.get(route, params={"origin": "Monitor", "target": company["tax_id"]}).json()
        self.assertEqual({"concluido": 1}, listing["counts"], listing)
        self.assertEqual([key], [r["protocol"] for r in listing["rows"]])
        for term in (key, "NOTAS.ZIP"):
            self.assertEqual(key, self.client.get(route, params={"search": term}).json()["rows"][0]["protocol"])
        self.assertEqual([], self.client.get(route, params={"search": "%"}).json()["rows"])
        self.assertEqual([], self.client.get(route, params={"status": "revisao"}).json()["rows"])
        self.assertEqual(409, self.client.post(route + "/" + key + "/retry").status_code)
        exported = self.client.get(route + "/archive", params={"protocols": key})
        self.assertEqual(200, exported.status_code)
        with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
            self.assertEqual([f"{company['tax_id']}/2026-11/{key}-1.xml"], z.namelist())
            self.assertEqual(xml, z.read(z.namelist()[0]))
        self.activate(self.b["id"])
        other = self.scope("/fiscal-monitor", self.b["id"])
        self.assertEqual([], self.client.get(other).json()["rows"])
        self.assertEqual(404, self.client.get(other + "/archive", params={"protocols": key}).status_code)
        self.assertEqual(404, self.client.post(other + "/" + key + "/retry").status_code)
        self.assertEqual(409, self.client.post(other + "/files", params=params, content=xml).status_code)
        self.activate(company["id"])
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE intake_files SET raw=? WHERE protocol=?", (b"divergente", key))
        self.assertEqual(409, self.client.get(route + "/archive", params={"protocols": key}).status_code)

    def test_review_and_retry_preserve_original_and_protocol(self):
        route = self.scope("/fiscal-monitor")
        params = {"target": self.a["tax_id"], "filename": "desconhecido.xml"}
        raw = b"<desconhecido/>"
        key = self.client.post(route + "/files", params=params, content=raw).json()["protocol"]
        self.assertTrue(intake.process(self.core.db))
        self.assertEqual({"revisao": 1}, self.client.get(route).json()["counts"])
        self.assertEqual(409, self.client.get(route + "/archive", params={"protocols": key}).status_code)
        self.assertEqual("fila", self.client.post(route + "/" + key + "/retry").json()["state"])
        self.assertEqual(raw, self.client.get(self.scope(f"/assisted/inbox/{key}/original")).content)
        self.assertEqual(422, self.client.post(route + "/files", params=params, content=b"").status_code)

    def test_sync_contact_and_capture_are_scoped_to_the_paired_installation(self):
        sync = self.scope("/integrations/sync")
        issued = self.client.post(sync, json={"name": "Monitor da matriz"}).json()
        headers = {"Authorization": "Bearer " + issued["token"]}
        queue = {"pending": 5, "errors": 2, "paused": False}
        def contact(report):
            return self.client.get("/integrations/v1/sync/binding", headers=headers | {"X-Escriture-Queue": json.dumps(report)})
        self.assertEqual(200, contact(queue).status_code)
        self.assertEqual(422, contact(queue | {"errors": 6}).status_code)
        self.assertEqual(200, self.client.get("/integrations/v1/sync/binding", headers=headers).status_code)
        row = self.client.get(sync).json()["installations"][0]
        self.assertEqual(queue, row["queue_status"])
        self.assertTrue(row["queue_reported_at"])
        sent = self.client.post("/integrations/v1/sync/files", params={"filename": "captura.xml"},
                                headers=headers, content=b"<documento/>")
        self.assertEqual(202, sent.status_code, sent.text)
        monitor = self.client.get(self.scope("/fiscal-monitor"), params={"origin": "Agente"}).json()
        self.assertEqual("Monitor da matriz", monitor["rows"][0]["installation"])
        self.assertEqual(sent.json()["protocol"], monitor["rows"][0]["protocol"])
        self.activate(self.b["id"])
        self.assertEqual([], self.client.get(self.scope("/integrations/sync", self.b["id"])).json()["installations"])

    def test_nfstock_and_desktop_deliver_independently_to_the_same_company(self):
        from tempfile import TemporaryDirectory
        from app.reception_vault import CompanyA1Vault
        from tests.test_document_preview import synthetic_xml

        target = self.a["tax_id"]
        xml = synthetic_xml("auditor_demo", target)
        service = self.app.state.nfstock
        vault_dir = TemporaryDirectory()
        self.addCleanup(vault_dir.cleanup)
        service.vault = CompanyA1Vault(self.core.db, directory=Path(vault_dir.name) / "keys")
        calls = []
        def fetch(crm, cnpj, token, cursor, page, **options):
            calls.append((cnpj, cursor, page))
            return {"total": 1, "paginas": 1, "pagina": 1, "documentos": [
                {"nsu": 7, "modelo": "55", "xml": xml.decode()}]}
        service.fetch = fetch
        remote = self.scope("/integrations/nfstock")
        configured = self.client.post(remote + "/settings", json={
            "crm": "52", "targets": [target], "interval_minutes": 60, "token": "fixture-token"})
        self.assertEqual(200, configured.status_code, configured.text)
        result = self.client.post(remote + "/sync", json={"target": target})
        self.assertEqual("completed", result.json()["state"], result.text)
        token = self.client.post(self.scope("/integrations/sync"), json={"name": "Estação local"}).json()["token"]
        upload = self.client.post("/integrations/v1/sync/files", params={"filename": "nota.xml"},
                                  headers={"Authorization": "Bearer " + token}, content=xml)
        self.assertEqual(202, upload.status_code)
        self.assertEqual([(target, 0, 1)], calls)
        self.assertEqual("7", self.client.get(remote).json()["states"][target]["cursor_text"])
        route = self.scope("/fiscal-monitor")
        self.assertEqual({"NF-Stock", "Agente"}, set(self.client.get(route).json()["sources"]))
        rows = self.client.get(route, params={"origin": "NF-Stock"}).json()["rows"]
        self.assertEqual(1, len(rows))
        key = rows[0]["protocol"]
        self.assertNotEqual(key, upload.json()["protocol"])
        self.assertEqual(404, self.client.post(route + "/" + key + "/retry").status_code)
        while intake.process(self.core.db):
            pass
        archive = self.client.get(route + "/archive", params={"protocols": key})
        self.assertEqual(200, archive.status_code, archive.text[:120] if archive.status_code != 200 else "")
        with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
            self.assertEqual(xml, z.read(z.namelist()[0]))


@unittest.skipUnless(DSN, "Requires disposable PostgreSQL 17")
class PostgresFiscalMonitorTests(PostgresFixture, FiscalMonitorTests):
    pass
