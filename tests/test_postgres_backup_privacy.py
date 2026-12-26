"""Real PostgreSQL: backups omit ephemeral authentication data, not fiscal originals."""
import hashlib
from pathlib import Path
import unittest
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from fastapi.testclient import TestClient
from app.api import create_app
from app.core import cnpj_digits
from tests.test_postgres_operational import DSN, PostgresFixture
from app.migration_checkpoint import canonical, encode_cell


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL 17')
class BackupPrivacyTests(PostgresFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = create_app(self.tmp.name)
        self.core = self.app.state.core
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        setup = self.client.post('/api/setup', json={
            'username': 'fixture', 'password': 'Senha-ficticia-123!'
        })
        self.assertEqual(200, setup.status_code, setup.text)
        self.client.headers['X-CSRF-Token'] = setup.json()['csrf_token']
        base = 'TEST00010001'
        company = self.client.post('/api/companies', json={
            'code': 'TESTE001', 'name': 'Fixture', 'tax_id': base+cnpj_digits(base),
            'regime': 'outros', 'state': 'SP', 'create_default_accounts': True
        })
        self.assertEqual(201, company.status_code, company.text)
        self.a = company.json()
        self.assertEqual(200, self.client.post('/api/context', json={
            'company_id': self.a['id'], 'period': '2026-11'
        }).status_code)

    def store(self, name, content):
        with self.core.db.transaction() as conn:
            conn.execute("""INSERT INTO stored_files(company_id,year,category,filename,sha256,content,created_at,created_by)
                         VALUES(?,2026,'originals',?,?,?,'now','fixture')""",
                         (self.a['id'], name, hashlib.sha256(content).hexdigest(), content))

    def test_capture_excludes_authentication_preserves_originals_and_live_session(self):
        from app.postgres_transfer import capture, data_digest, restore_new

        self.store('invoice.xml', b'<fixture>original</fixture>')
        with self.core.db.transaction() as conn:
            conn.execute("INSERT INTO login_attempts VALUES('synthetic-attempt',1,0)")
        with self.core.db.read() as conn:
            session_count = conn.execute('SELECT count(*) FROM sessions').fetchone()[0]
        self.assertGreater(session_count, 0)
        path = Path(self.tmp.name)/'private.zip'
        manifest = capture(self.core.db, path)
        with ZipFile(path) as z:
            for table in ('sessions','session_contexts','login_attempts'):
                self.assertEqual(0, len(z.read(table+'.jsonl')))
                self.assertEqual(data_digest([]), manifest['tables'][table])
            self.assertEqual(1, manifest['tables']['stored_files']['count'])
        result = restore_new(self.core.db,path,verify_only=True)
        self.assertEqual('verified',result['status'])
        with self.core.db.read() as conn:
            self.assertEqual(session_count,conn.execute('SELECT count(*) FROM sessions').fetchone()[0])
            self.assertEqual(1,conn.execute('SELECT count(*) FROM login_attempts').fetchone()[0])
            self.assertEqual(b'<fixture>original</fixture>',conn.execute('SELECT content FROM stored_files').fetchone()[0])
        self.assertEqual(200,self.client.get('/api/session').status_code)

    def test_secret_originals_fail_closed_and_preserve_source(self):
        from app.postgres_transfer import capture

        for name, content in [('fixture.PFX', b'fake-container'),('fixture.txt', b'-----BEGIN PRIVATE KEY-----'),('certificate.xml', b'-----BEGIN CERTIFICATE-----')]:
            with self.subTest(name=name):
                self.store(name,content)
                path=Path(self.tmp.name)/(name+'.zip')
                with self.assertRaisesRegex(ValueError,'certificado ou segredo'):
                    capture(self.core.db,path)
                self.assertFalse(path.exists())
                with self.core.db.transaction() as conn:
                    self.assertEqual(content,conn.execute('SELECT content FROM stored_files WHERE filename=?',(name,)).fetchone()[0])
                    conn.execute('DELETE FROM stored_files WHERE filename=?',(name,))

    def test_partial_capture_removed_but_existing_file_untouched(self):
        from app.postgres_transfer import capture

        path=Path(self.tmp.name)/'cancel.zip'
        calls=0
        def cancel():
            nonlocal calls
            calls+=1
            return calls>=8
        with self.assertRaises(ValueError):
            capture(self.core.db,path,cancel)
        self.assertFalse(path.exists())
        path.write_bytes(b'prior-backup')
        with self.assertRaises(FileExistsError):
            capture(self.core.db,path)
        self.assertEqual(b'prior-backup',path.read_bytes())

    def test_historical_backup_with_session_rows_still_restores_without_sessions(self):
        from dataclasses import replace
        from psycopg import sql
        from app.postgres_operational import OperationalDatabase
        from app.postgres_transfer import capture, data_digest, pg_rows, restore_new

        path=Path(self.tmp.name)/'new.zip'
        manifest=capture(self.core.db,path)
        old=Path(self.tmp.name)/'old.zip'
        from app.postgres_backend import PostgresDatabase
        with PostgresDatabase(self.core.db.settings).read() as conn:
            rows=list(pg_rows(conn,'sessions'))
        self.assertTrue(rows)
        manifest['tables']['sessions']=data_digest(rows)
        with ZipFile(path) as src, ZipFile(old,'x',ZIP_DEFLATED) as dst:
            for name in src.namelist():
                if name=='manifest.json':
                    dst.writestr(name,canonical(manifest))
                elif name=='sessions.jsonl':
                    dst.writestr(name,b''.join(canonical([encode_cell(v) for v in row])+b'\n' for row in rows))
                else:
                    dst.writestr(name,src.read(name))
        result=restore_new(self.core.db,old)
        self.assertFalse(result['activated'])
        try:
            restored=OperationalDatabase(replace(self.core.db.settings,schema=result['schema']),self.tmp.name)
            with restored.read() as conn:
                self.assertEqual(0,conn.execute('SELECT count(*) FROM sessions').fetchone()[0])
        finally:
            with PostgresDatabase(self.core.db.settings).transaction() as conn:
                conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(result['schema'])))
