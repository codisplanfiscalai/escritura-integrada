import hashlib
import os
import unittest
from pathlib import Path
from app import intake
from tests import test_core as fixtures
from tests.test_postgres_operational import PostgresFixture


class SyncAgentTests(unittest.TestCase):
    setUp, tearDown = fixtures.CoreApiTests.setUp, fixtures.CoreApiTests.tearDown
    create_company, activate, scope = (
        fixtures.CoreApiTests.create_company,
        fixtures.CoreApiTests.activate,
        fixtures.CoreApiTests.scope,
    )

    def test_branch_state_follows_registration(self):
        self.a = self.create_company("MONITORMATRIZ", "123456780001")
        self.activate(self.a["id"])
        base = self.scope("/integrations/monitor")
        branch_tax = "123456780002" + fixtures.cnpj_digits("123456780002")
        response = self.client.post(self.scope("/masters/establishment"), json=dict(
            code="FILIAL", name="Filial na Bahia", tax_id=branch_tax, data={"state":"BA"}))
        self.assertEqual(response.status_code, 201, response.text)
        unit, = self.client.get(base).json()["units"]
        self.assertEqual(unit["uf"], "29")
        result = self.client.post(base, json=dict(name="Filial", unit=unit["id"], policy=dict(
            mode="local", services=["NF-e"], science=True, uf="35")))
        self.assertEqual(result.status_code, 201, result.text)
        headers = {"Authorization": "Bearer " + result.json()["token"]}
        def binding():
            return self.client.get("/integrations/v1/monitor/binding", headers=headers).json()
        self.assertEqual(binding()["monitor_settings"]["uf"], "29")
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE masters SET data_json=? WHERE company_id=? AND id=?",
                         ('{"state":"SC"}', self.a["id"], unit["id"]))
        self.assertEqual(binding()["monitor_settings"]["uf"], "42")

    def test_company_setup_rotation_revocation_and_detached_receipt(self):
        self.a = self.create_company("SINCRONIZA", "123456780001")
        self.activate(self.a["id"])
        admin = self.scope("/integrations/monitor")
        issued = self.client.post(admin, json={"name": "ERP matriz", "unit": None})
        self.assertEqual(issued.status_code, 201, issued.text)
        result = issued.json()
        h = {"Authorization": "Bearer " + result["token"]}
        base = "/integrations/v1/monitor"
        listing = self.client.get(admin)
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertNotIn(result["token"], listing.text)
        self.assertIsNone(result["expires_in"])
        self.assertIsNone(listing.json()["installations"][0]["expires"])
        policy_url = self.scope("/integrations/credentials/") + result["id"] + "/policy"
        self.assertEqual(self.client.post(policy_url, json={"expires_in":86400,"requests_per_minute":60}).status_code, 200)
        initial_expiry = self.client.get(admin).json()["installations"][0]["expires"]
        self.assertIsNotNone(initial_expiry)
        binding = self.client.get(base + "/binding", headers=h)
        self.assertEqual(binding.status_code, 200, binding.text)
        self.assertEqual(binding.json()["establishment"], self.a["tax_id"])
        self.assertIsNone(binding.json()["monitor_settings"])
        self.assertEqual(binding.json()["uf"], "35")
        self.assertNotIn("env", binding.json())
        raw = (
            (Path(__file__).parent / "fixtures/nfe_ficticia.xml")
            .read_bytes()
            .replace(b"<tpAmb>2", b"<tpAmb>1")
        )

        def upload(data, name, headers):
            return self.client.post(
                base + "/files",
                params={"filename": name},
                headers=headers,
                content=data,
            )

        received = upload(raw, "nota.bin", h)
        self.assertEqual(received.status_code, 202, received.text)
        key = received.json()["protocol"]
        self.assertEqual(received.json()["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertTrue(intake.process(self.core.db))
        detail = self.client.get(base + "/receipts/" + key, headers=h)
        self.assertEqual(detail.json()["files"][0]["state"], "disponivel", detail.text)
        preview = self.client.post(
            self.scope("/assisted/inbox/" + key + "/preview"),
            json={"positions": [1], "period": "2026-11"},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        testing = upload(raw.replace(b"<tpAmb>1", b"<tpAmb>2"), "ensaio.xml", h).json()[
            "protocol"
        ]
        intake.process(self.core.db)
        self.assertEqual(
            self.client.post(
                self.scope("/assisted/inbox/" + testing + "/preview"),
                json={"positions": [1], "period": "2026-11"},
            ).status_code,
            409,
        )
        # Rotacionar mantém todos os recibos e a idempotência da instalação.
        token = self.client.post(
            admin + "/" + result["id"] + "/rotate", json={}
        ).json()["token"]
        self.assertEqual(self.client.get(base + "/binding", headers=h).status_code, 401)
        h = {"Authorization": "Bearer " + token}
        self.assertEqual(self.client.get(admin).json()["installations"][0]["expires"], initial_expiry)
        self.assertEqual(self.client.post(policy_url, json={"expires_in":None,"requests_per_minute":None}).status_code, 200)
        self.assertIsNone(self.client.get(admin).json()["installations"][0]["expires"])
        self.assertEqual(upload(raw, "outro-nome.xml", h).json()["protocol"], key)
        self.assertEqual(
            self.client.get(base + "/receipts/" + key, headers=h).status_code, 200
        )
        path = admin + "/" + result["id"] + "/settings"
        policy = dict(mode="local", services=["NF-e"], uf="29", science=False, folders=[r"C:\Fiscal"])
        saved = self.client.post(path, json={"policy":policy, "version":0})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.post(path, json={"policy":policy, "version":0}).status_code, 409)
        self.assertEqual(self.client.post(path, json={"policy":policy | {"services":["RS NF-e"]}, "version":1}).status_code, 422)
        self.assertEqual(self.client.get(base + "/binding", headers=h).json()["monitor_settings"], policy | {"uf":"35"})
        legacy = "/integrations/v1/sync"
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE sync_installations SET analytics=1 WHERE credential=?", (result["id"],))
        self.assertTrue(self.client.get(legacy + "/binding", headers=h).json()["local_analytics"])
        self.assertFalse(self.client.get(base + "/binding", headers=h).json()["local_analytics"])
        self.assertEqual(self.client.get(legacy + "/binding", headers=h).json()["installation_id"], result["id"])
        self.assertEqual(self.client.get(legacy + "/monitor/fiscal", headers=h).status_code, 426)
        pending = raw.replace(b"Nota fiscal", b"Nota fiscal do cliente") + b"\n"
        accepted = self.client.post(legacy + "/files", params={"filename": "pendente.xml"}, headers=h, content=pending)
        self.assertEqual(accepted.status_code, 202, accepted.text)
        self.assertEqual(upload(pending, "retomada.xml", h).json()["protocol"], accepted.json()["protocol"])
        self.assertEqual(self.client.get(legacy + "/receipts/" + key, headers=h).json()["protocol"], key)
        self.assertEqual(self.client.post(base+"/folders", headers=h, json={"folders":[r"C:\Fiscal"]}).status_code, 200)
        row, = self.client.get(admin).json()["installations"]
        self.assertEqual((row["id"], row["version"], row["folders"]), (result["id"], 1, [r"C:\Fiscal"]))
        for platform in ("linux", "macos"):
            folders = ["/srv/fiscal/Matriz", "/srv/fiscal/matriz"]
            local = self.client.post(base+"/folders", headers=h, json={"folders":folders, "platform":platform})
            self.assertEqual(local.status_code, 200, local.text)
            self.assertEqual(self.client.get(base+"/binding",headers=h).json()["registered_folders"], folders)
            self.assertEqual(self.client.post(base+"/folders", headers=h, json={"folders":["/srv/../tmp"], "platform":platform}).status_code, 422)
        self.activate(self.b["id"])
        other_admin = f"/api/companies/{self.b['id']}/integrations/monitor"
        response = self.client.post(other_admin, json={"name": "Outro ERP"})
        self.assertEqual(response.status_code, 201, response.text)
        other = response.json()
        hb = {"Authorization": "Bearer " + other["token"]}
        self.assertEqual(
            self.client.get(base + "/receipts/" + key, headers=hb).status_code, 404
        )
        self.assertEqual(
            self.client.post(
                other_admin + "/" + result["id"] + "/rotate", json={}
            ).status_code,
            404,
        )
        self.activate(self.a["id"])
        self.client.post(admin + "/" + result["id"] + "/revoke", json={})
        self.assertEqual(upload(raw, "nota.xml", h).status_code, 401)


@unittest.skipUnless(
    os.getenv("ESCRITURA_POSTGRES_TEST_DSN"), "Requires disposable PostgreSQL"
)
class PostgresSyncAgentTests(PostgresFixture, SyncAgentTests):
    pass

@unittest.skipUnless(os.environ.get("ESCRITURA_POSTGRES_TEST_DSN"), "Exige PostgreSQL")
class IntakeSchemaUpgradeTests(unittest.TestCase):
    def test_preview_history_and_backup_keep_originals_and_protocols(self):
        import tempfile
        import uuid
        from unittest.mock import patch
        import psycopg
        from psycopg import sql
        from app import postgres_operational as pg, postgres_transfer as transfer
        from app.postgres_intake_history import historical_plan, intake_tables_at

        dsn = os.environ["ESCRITURA_POSTGRES_TEST_DSN"]
        schema = "intake_legacy_" + uuid.uuid4().hex
        settings = pg.PostgresSettings(dsn, schema=schema)
        legacy = historical_plan(pg.migrations(), pg.DATA)
        raw = pg.PostgresDatabase(settings)
        with psycopg.connect(dsn, autocommit=True) as admin, tempfile.TemporaryDirectory() as folder:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                with raw.transaction() as conn:
                    transfer.native_schema(conn, plan=legacy)
                    conn.execute("""INSERT INTO companies(code,name,tax_id,regime,created_at,updated_at)
                        VALUES('P93','Empresa fictícia','12345678000195','simples','2026-11-01','2026-11-01')""")
                    conn.execute("""INSERT INTO rtc_receipts VALUES(1,'recibo-preservado',0)""")
                    conn.execute("""INSERT INTO intake_batches
                        (protocol,company_id,credential,establishment,env,origin,created,sha,raw,filename,state)
                        VALUES('protocolo',1,'erp','12345678000195','documental','ERP','2026-11-01','hash',%s,'exemplo.xml','recebido')""",
                                 (b'<exemplo/>',))
                old_backup = Path(folder) / "historico.zip"
                with patch.object(transfer, 'migrations', return_value=legacy), \
                     patch.object(transfer, 'tables_at', return_value=intake_tables_at(len(legacy), legacy, pg.tables_at)):
                    transfer.capture(raw, old_backup)
                with self.assertRaises(pg.MigrationHistoryError):
                    pg.OperationalDatabase(settings,folder,upgrade=False)
                current = pg.OperationalDatabase(settings,folder)
                with current.read() as conn:
                    self.assertEqual(b'<exemplo/>',bytes(conn.execute("SELECT raw FROM intake_batches WHERE protocol='protocolo'").fetchone()[0]))
                    self.assertEqual('recibo-preservado',conn.execute("SELECT receipt FROM rtc_receipts").fetchone()[0])
                    self.assertEqual([m.name for m in pg.migrations()], [r['name'] for r in conn.execute('SELECT name FROM _escritura_migrations ORDER BY version')])
                pg.OperationalDatabase(settings,folder,upgrade=False)
                self.assertEqual('verified',transfer.restore_new(current,old_backup,verify_only=True)['status'])
            finally:
                admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
