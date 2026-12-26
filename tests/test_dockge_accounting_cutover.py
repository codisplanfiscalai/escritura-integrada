"""Synthetic SQLite-to-PostgreSQL cutover through the startup and accounting APIs."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import create_app
import test_core as fixtures

DSN = os.environ.get('ESCRITURA_POSTGRES_TEST_DSN')


@unittest.skipUnless(DSN, 'Requires a disposable PostgreSQL server')
class AccountingCutoverTests(unittest.TestCase):
    setUp = fixtures.CoreApiTests.setUp
    tearDown = fixtures.CoreApiTests.tearDown
    create_company = fixtures.CoreApiTests.create_company
    activate = fixtures.CoreApiTests.activate
    scope = fixtures.CoreApiTests.scope
    journal = fixtures.CoreApiTests.journal

    def test_balances_reversals_and_new_posting_survive_dockge_restart(self):
        import psycopg
        from psycopg import sql
        from app.postgres_operational import PostgresSettings
        from app.postgres_transfer import prepare_container

        def post(client, payload, cid=None):
            response = client.post(self.scope('/journals', cid), json=payload)
            self.assertEqual(201, response.status_code, response.text)
            return response.json()

        def report(client, period, cid=None):
            response = client.get(self.scope(f'/reports/trial-balance?period={period}', cid))
            self.assertEqual(200, response.status_code, response.text)
            return response.json()

        self.core.create_journal(self.a['id'], self.journal('opening', '100.00', '2026-10-31'), 'teste')
        entry_payload = self.journal('replay-me', '25.50')
        entry = post(self.client, entry_payload)
        reversal = self.core.reverse_journal(self.a['id'], entry['id'],
            {'date': '2026-12-02', 'reason': 'Estorno sintético'}, 'teste')
        other = {a['access_code']: a['id'] for a in self.core.accounts(self.b['id'])}
        self.core.create_journal(self.b['id'], self.journal('other', '999.99') | {'lines': [
            {'account_id': other['3'], 'debit': '999.99'},
            {'account_id': other['5'], 'credit': '999.99'}]}, 'teste')
        source = self.core.db
        with source.transaction() as conn:
            conn.execute("INSERT INTO bulk_deleted_movements VALUES('journals',50000,?,'old-deleted','2026-11-18')",
                         (self.a['id'],))
        source_reports = {
            (self.a['id'], '2026-11'): report(self.client, '2026-11'),
            (self.a['id'], '2026-12'): report(self.client, '2026-12'),
            (self.b['id'], '2026-11'): report(self.client, '2026-11', self.b['id']),
        }
        source_rows = self.core.journals(self.a['id'])
        source_b = self.core.journals(self.b['id'])

        schema = 'test_cutover_' + uuid.uuid4().hex
        admin = self.enterContext(psycopg.connect(DSN, autocommit=True))
        admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        self.addCleanup(admin.execute, sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = PostgresSettings(DSN, schema=schema)
        with patch.dict(os.environ, ESCRITURA_DATABASE_BACKEND='postgresql', ESCRITURA_DATABASE_URL=DSN,
                        ESCRITURA_DATABASE_SCHEMA=schema, ESCRITURA_DATA_DIR=str(data),
                        ESCRITURA_MIGRATION_SOURCE=str(source.path)):
            prepare_container(settings, data)
            migrated = create_app(data)
            client = self.enterContext(closing(TestClient(migrated)))
            login = client.post('/api/login', json={'username': 'teste', 'password': 'Senha-ficticia-123!'})
            self.assertEqual(200, login.status_code, login.text)
            client.headers['X-CSRF-Token'] = login.json()['csrf_token']
            self.activate(self.a['id'], client=client)
            for (cid, period), expected in source_reports.items():
                self.assertEqual(expected, report(client, period, cid))
            self.assertEqual(source_rows, migrated.state.core.journals(self.a['id']))
            self.assertEqual(source_b, migrated.state.core.journals(self.b['id']))
            self.assertEqual(entry['id'], reversal['reversal_of'])
            replay = post(client, entry_payload)
            self.assertTrue(replay['duplicate'])
            self.assertEqual(entry['id'], replay['id'])
            denied = client.post(self.scope('/journals'), json=self.journal('old-deleted'))
            self.assertEqual(409, denied.status_code, denied.text)
            self.assertEqual('movement_deleted', denied.json()['code'])
            new = post(client, self.journal('after-cutover', '7.89'))
            self.assertGreater(new['id'], 50000)
            prepare_container(settings, data)
            restarted = create_app(data).state.core
            self.assertEqual(source_b, restarted.journals(self.b['id']))
            self.assertEqual(1, sum(j['id'] == new['id'] for j in restarted.journals(self.a['id'])))
            with restarted.db.read() as conn:
                self.assertEqual(1, conn.execute('SELECT count(*) AS n FROM _escritura_import').fetchone()['n'])
            self.assertFalse((data / 'escritura.sqlite3').exists())
        self.assertEqual(source_rows, self.core.journals(self.a['id']))
        self.assertEqual(source_b, self.core.journals(self.b['id']))
