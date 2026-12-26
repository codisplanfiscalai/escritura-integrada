"""One synthetic fiscal/accounting case across SQLite cutover and PG backup recovery."""
import base64
from contextlib import closing
from dataclasses import replace
import io
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfReader
from app.api import create_app
import test_core as base
import test_sped_native_export as native
import test_sped_native_dates_situation as dates

DSN = os.environ.get('ESCRITURA_POSTGRES_TEST_DSN')


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL 17')
class RecoveryCompositionTests(unittest.TestCase):
    for name in ('setUp','tearDown','scope','create_company','activate','journal'):
        locals()[name]=getattr(base.CoreApiTests,name)
    source_batch=native.NativeExportApiTests.source_batch

    def test_import_and_posting_survive_migration_backup_and_isolated_restore(self):
        import psycopg
        from psycopg import sql
        from app.postgres_operational import PostgresSettings
        from app.postgres_transfer import prepare_container
        from app.backup_backends import select_backend
        from app.backup_crypto import Secret

        raw=dates.mixed_source(self.a['tax_id'])
        batch,_=self.source_batch(raw)
        self.assertTrue(batch['can_confirm'],batch['issues'])
        self.core.create_journal(self.a['id'],self.journal('release-joint','100.00'),'fixture')
        body={'period':'2026-11','import_id':batch['id']}
        endpoint=self.scope('/sped-generator/consolidation-export')
        trial=self.scope('/business-reports/trial-balance?start=2026-11-01&end=2026-11-30')

        def read_state(client):
            individual=client.post(endpoint,json=body)
            grouped=client.post(endpoint,json=body|{'consolidate_nfce':True})
            self.assertEqual(200,individual.status_code,individual.text)
            self.assertEqual(200,grouped.status_code,grouped.text)
            self.assertEqual(raw,base64.b64decode(individual.json()['content_base64']))
            data=grouped.json()
            self.assertTrue(data['consolidated'])
            self.assertEqual(4,len(dates.expected(base64.b64decode(data['content_base64']))))
            self.assertEqual(15000,sum(g['total_cents'] for g in data['trace']))
            report=client.get(trial)
            self.assertEqual(200,report.status_code,report.text)
            self.assertEqual(10000,report.json()['totals']['debit_cents'])
            self.assertEqual(10000,report.json()['totals']['credit_cents'])
            pdf=client.get(trial+'&format=pdf')
            self.assertEqual(200,pdf.status_code)
            self.assertIn('100,00',' '.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages))
            return data['content_base64'], data['source_sha256'], report.json()

        expected=read_state(self.client)
        source=self.core.db
        schema='test_joined_'+uuid.uuid4().hex
        admin=self.enterContext(psycopg.connect(DSN,autocommit=True))
        admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        self.addCleanup(admin.execute,sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings=PostgresSettings(DSN,schema=schema)

        def login(app):
            client=self.enterContext(closing(TestClient(app)))
            response=client.post('/api/login',json={'username':'teste','password':'Senha-ficticia-123!'})
            self.assertEqual(200,response.status_code,response.text)
            client.headers['X-CSRF-Token']=response.json()['csrf_token']
            self.activate(self.a['id'],client=client)
            return client

        with patch.dict(os.environ,ESCRITURA_DATABASE_BACKEND='postgresql',ESCRITURA_DATABASE_URL=DSN,
                        ESCRITURA_DATABASE_SCHEMA=schema,ESCRITURA_DATA_DIR=str(folder),
                        ESCRITURA_MIGRATION_SOURCE=str(source.path)):
            prepare_container(settings,folder)
            app=create_app(folder)
            client=login(app)
            self.assertEqual(expected,read_state(client))
            adapter=select_backend(app.state.db)
            secret=Secret('raw',os.urandom(32))
            archive=folder/'candidate.eibk'
            checksum=adapter.capture(archive,'fixture',secret,lambda:False,folder)
            records=[]
            adapter.verify(archive,checksum,secret,lambda:False,folder,records.append)
            self.assertEqual('verified',records[0]['status'])
            result=adapter.restore(archive,folder/'recovered',checksum,lambda _:secret,folder)
            self.assertFalse(result['activated'])
            recovered=result['schema']
            self.addCleanup(admin.execute,sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(recovered)))
            with patch.dict(os.environ,ESCRITURA_DATABASE_SCHEMA=recovered,ESCRITURA_MIGRATION_SOURCE=''):
                restored=create_app(folder)
                with restored.state.db.read() as conn:
                    self.assertEqual(0,conn.execute('SELECT count(*) FROM sessions').fetchone()[0])
                restored_client=login(restored)
                self.assertEqual(expected,read_state(restored_client))
                self.assertEqual([],restored.state.core.journals(self.b['id']))
                self.assertEqual(1,len(restored.state.core.journals(self.a['id'])))
            self.assertEqual(expected,read_state(client))
            self.assertFalse((folder/'escritura.sqlite3').exists())
        self.assertEqual(expected,read_state(self.client))
