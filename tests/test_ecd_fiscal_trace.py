"""Read-only historical evidence, not an ECD file or a fiscal attestation."""
import unittest
from fastapi.testclient import TestClient
import test_ecd_daily_compatibility as daily
import test_postgres_operational as pg
from app.core import digest


class TraceTests(daily.EcdDailyCompatibilityTests):
    def trace(self, *, end='2026-11-30', enabled=True, client=None):
        self.accounting_context()
        return (client or self.client).get(self.scope('/sped-generator/accounting-snapshot'),
            params={'start': '2026-11-01', 'end': end, 'include_fiscal_trace': str(enabled).lower()})

    def test_historical_sources_compensation_and_cutoff(self):
        self.mode('daily')
        model = self.model()
        docs = [self.sale('TRACE-1', '10.01'), self.sale('TRACE-2', '20.02')]
        original = self.generate(docs, model)['journals'][0]['id']
        compensation = self.reverse(docs[1])['journal']['id']
        self.activate(self.b['id'])
        other_model = self.model('OTHER-TRACE', cid=self.b['id'])
        other = self.sale('OTHER-TRACE', '99.99', cid=self.b['id'])
        self.post('/fiscal-sales-accounting/generate', self.payload([other], other_model, 'other-trace', version=0), cid=self.b['id'])
        self.accounting_context()
        before = self.database_hash()
        plain = self.trace(enabled=False)
        self.assertEqual(200, plain.status_code, plain.text)
        self.assertNotIn('fiscal_accounting_trace', plain.json()['snapshot'])
        self.assertEqual(plain.content, self.export().content)
        response = self.trace()
        self.assertEqual(200, response.status_code, response.text)
        result = response.json()
        self.assertEqual(digest(result['snapshot']), response.headers['X-Snapshot-SHA256'])
        snapshot = result['snapshot']
        history = snapshot.pop('fiscal_accounting_trace')
        self.assertEqual(plain.json()['snapshot'], snapshot)
        self.assertFalse(history['complete_history_attested'])
        self.assertEqual(3, len(history['events']))
        first, second, reversal = history['events']
        self.assertEqual([d['id'] for d in docs], [first['document_id'], second['document_id']])
        self.assertEqual([original, original, compensation], [x['journal_id'] for x in history['events']])
        self.assertEqual(['source', 'source', 'compensation'], [x['relationship'] for x in history['events']])
        self.assertEqual(['1001', '2002', '2002'], [x['recorded_total']['cents'] for x in history['events']])
        self.assertEqual(original, reversal['source_journal_id'])
        self.assertEqual({'audit_id','document_id','journal_id','relationship','recorded_total'}, set(first))
        self.assertEqual(2, len(self.trace(end='2026-11-08').json()['snapshot']['fiscal_accounting_trace']['events']))
        self.assertEqual(response.content, self.trace().content)
        self.assertEqual(before, self.database_hash())

    def test_optional_trace_requires_fiscal_read_and_live_revocation(self):
        self.accounting_context()
        grants = [{'company_id': self.a['id'], 'routine': routine, 'action': action, 'effect': 'allow'}
                  for routine, action in [('accounting.journals', 'read'), ('accounting.journals', 'export'),
                                         ('accounting.accounts', 'read')]]
        r = self.client.post('/api/users', json={'username':'trace-reader','password':'Trace-Sintetico-123!',
            'role':'custom','company_ids':[self.a['id']],'permissions':grants})
        self.assertEqual(201, r.status_code, r.text)
        uid = r.json()['id']
        with TestClient(self.app) as reader:
            login = reader.post('/api/login', json={'username':'trace-reader','password':'Trace-Sintetico-123!'})
            reader.headers['X-CSRF-Token'] = login.json()['csrf_token']
            context = reader.post('/api/context', json={'company_id':self.a['id'],'period':'2026-11','module':'accounting'})
            self.assertEqual(200, context.status_code, context.text)
            self.assertEqual(200, self.trace(enabled=False, client=reader).status_code)
            self.assertEqual(403, self.trace(client=reader).status_code)
            with self.core.db.transaction() as conn:
                conn.execute("INSERT INTO user_permissions(user_id,company_id,routine,action,effect) VALUES(?,?,'fiscal.documents','read','allow')", (uid,self.a['id']))
            self.assertEqual(200, self.trace(client=reader).status_code)
            with self.core.db.transaction() as conn:
                conn.execute("UPDATE user_permissions SET effect='deny' WHERE user_id=? AND routine='fiscal.documents'", (uid,))
            self.assertEqual(403, self.trace(client=reader).status_code)
            self.assertEqual(200, self.trace(enabled=False, client=reader).status_code)


@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL 17')
class PostgresTraceTests(pg.PostgresFixture, TraceTests):
    database_hash = pg.PostgresSalesTests.snapshot
