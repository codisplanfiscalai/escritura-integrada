"""Synthetic native/imported opening evidence via the actual snapshot endpoint."""
import base64
import unittest

from fastapi.testclient import TestClient
from app.core import digest
import test_ecd_snapshot as existing
import test_postgres_operational as pg


class OpeningCases:
    def export_trace(self, start='2025-01-01', end='2025-12-31', enabled=True, client=None):
        return (client or self.client).get(self.scope('/sped-generator/accounting-snapshot'),
            params={'start':start, 'end':end, 'include_opening_trace':str(enabled).lower()})

    def traced(self, *args, **kw):
        response = self.export_trace(*args, **kw)
        self.assertEqual(200,response.status_code,response.text)
        result = response.json()
        self.assertEqual(digest(result['snapshot']), response.headers['X-Snapshot-SHA256'])
        return result['snapshot']['opening_continuity_trace'], result['snapshot']

    def import_opening(self, layout='openings-v1', day='2025-01-01', cid=None):
        cid = cid or self.a['id']
        raw = ('id;date;document;history;account;debit;credit;cost_center\n'
               f'ab1;{day};CSV;Histórico;3;12.34;0.00;\n'
               f'ab1;{day};CSV;Histórico;5;0.00;12.34;\n').encode()
        if layout.endswith('-v2'):
            lines=raw.decode().splitlines()
            raw=(lines[0]+';participant_code\n'+'\n'.join(line+';' for line in lines[1:])+'\n').encode()
        r = self.client.post(self.scope('/module-imports/preview',cid), json={'module':'accounting',
            'layout':layout,'year':2025,'filename':'abertura.csv','content_base64':base64.b64encode(raw).decode()})
        self.assertEqual(200,r.status_code,r.text)
        batch=r.json()
        r=self.client.post(self.scope(f"/module-imports/{batch['id']}/confirm",cid),json={'module':'accounting',
            'fingerprint':batch['fingerprint'],'selected':[record['_selection'] for record in batch['records']]})
        self.assertEqual(200,r.status_code,r.text)
        return batch,r.json()['written'][0]['id']

    def test_opening_trace_real_import_native_reversal_scope_and_arithmetic(self):
        self.create('past','2024-12-31','10.01')
        batch, imported = self.import_opening()
        native = self.core.create_opening(self.a['id'], self.journal('manual-opening','4.56','2025-01-02'),'teste')
        self.create('regular-same-day','2025-01-01','0.25')
        ordinary = self.create('same-description-not-open','2025-01-02','7.89')
        # Ordinary journal despite suggestive text; source type is never guessed.
        with self.core.db.transaction() as conn:
            conn.execute("UPDATE journals SET history='Saldos iniciais: descrição comum' WHERE company_id=? AND id=?",(self.a['id'],ordinary['id']))
        rev = self.core.reverse_journal(self.a['id'],imported,{'date':'2025-02-02','reason':'Estorno revisado'},'teste')
        self.activate_accounting(self.b['id'])
        # Isolated second-company actual opening via the same native method.
        codes={r['access_code']:r['id'] for r in self.core.accounts(self.b['id'])}
        self.core.create_opening(self.b['id'],{'date':'2025-01-01','history':'Abertura de outra empresa',
          'lines':[{'account_id':codes['3'],'debit':'99.99'},{'account_id':codes['5'],'credit':'99.99'}]},'teste')
        self.activate_accounting()
        before=self.database_hash()
        trace,s = self.traced(end='2025-02-28')
        self.assertEqual({imported,native['id']},{r['journal_id'] for r in trace['opening_sources']})
        self.assertEqual(batch['fingerprint'],next(r for r in trace['opening_sources'] if r['journal_id']==imported)['sources'][0]['fingerprint'])
        self.assertEqual('recorded_in_snapshot',next(r for r in trace['opening_sources'] if r['journal_id']==imported)['reversal_status'])
        self.assertEqual('2025-02-02',next(r for r in trace['opening_sources'] if r['journal_id']==imported)['reversal_date_in_snapshot'])
        self.assertEqual(['2025-01-01','2025-01-02','2025-02-02'],[a['date'] for a in trace['opening_days']])
        first, second, third = [next(r for r in a['rows'] if r['account_id']==self.aid['3']) for a in trace['opening_days']]
        self.assertEqual('1001',first['recorded_before_day']['cents'])
        self.assertEqual('1234',first['opening_signed_movement']['cents'])
        self.assertEqual('25',first['other_signed_movement']['cents'])
        self.assertEqual('2260',first['recorded_after_day']['cents'])
        self.assertTrue(first['prior_nonzero_and_opening_same_account_center'])
        self.assertEqual('456',second['opening_signed_movement']['cents'])
        self.assertEqual('789',second['other_signed_movement']['cents'])
        self.assertEqual([rev['id']],trace['opening_days'][-1]['opening_reversal_journal_ids'])
        self.assertEqual('-1234',third['opening_reversal_signed_movement']['cents'])
        self.assertEqual('2271',third['recorded_after_day']['cents'])
        self.assertEqual('2271',next(r for r in s['monthly_balances'][-1]['balances'] if r['account_id']==self.aid['3'])['recorded_closing']['cents'])
        self.assertIsNone(third['ecd_i155_opening'])
        self.assertIsNone(third['ecd_i157_previous_account'])
        partial,_=self.traced(end='2025-01-31')
        r=next(r for r in partial['opening_sources'] if r['journal_id']==imported)
        self.assertEqual('linked_target_not_in_snapshot',r['reversal_status'])
        self.assertIsNone(r['reversal_date_in_snapshot'])
        self.assertEqual(2,len(partial['opening_days']))
        self.assertEqual('3505',next(r for r in partial['recorded_at_end'] if r['account_id']==self.aid['3'])['recorded_balance']['cents'])
        self.assertEqual(before,self.database_hash())

    def test_default_byte_identical_and_missing_distinct_from_zero(self):
        baseline = self.export_trace(enabled=False)
        self.assertEqual(baseline.content,self.get().content)
        trace,s=self.traced()
        self.assertEqual([],trace['recorded_before_scope'])
        self.assertEqual([],trace['recorded_at_end'])
        self.assertIsNone(trace['attested_opening_balances'])
        self.assertTrue(trace['no_rows_does_not_attest_zero'])
        s.pop('opening_continuity_trace')
        self.assertEqual(baseline.json()['snapshot'],s)
        first=self.core.create_opening(self.a['id'],self.journal('a','1.00','2025-01-01'),'teste')
        self.core.reverse_journal(self.a['id'],first['id'],{'date':'2025-01-02','reason':'Estorno'},'teste')
        self.core.create_opening(self.a['id'],self.journal('b','2.00','2025-02-01'),'teste')
        trace,_ = self.traced(start='2025-02-01',end='2025-02-28')
        a,b,c=[next(r for r in day['rows'] if r['account_id']==self.aid['3']) for day in trace['opening_days']]
        self.assertIsNone(a['recorded_before_day'])
        self.assertEqual('0',b['recorded_after_day']['cents'])
        self.assertEqual('0',c['recorded_before_day']['cents'])
        self.assertFalse(c['prior_nonzero_and_opening_same_account_center'])
        self.assertEqual([False,False,True],[x['in_requested_range'] for x in trace['opening_days']])

    def test_center_scope_and_confirmed_regular_import_not_opening(self):
        cc=self.core.save_cost_center(self.a['id'],{'code':'CC-001','name':'Centro sintético'},'teste')
        self.create('pre','2024-12-31','3.00')
        self.core.create_opening(self.a['id'],self.journal('center','1.00','2025-01-02',center=cc['id']),'teste')
        self.import_opening('journals-v1',day='2025-01-03')
        trace,_=self.traced()
        self.assertEqual(1,len(trace['opening_sources']))
        self.assertEqual(1,len(trace['opening_days']))
        row=next(x for x in trace['opening_days'][0]['rows'] if x['account_id']==self.aid['3'])
        self.assertEqual(cc['id'],row['cost_center_id'])
        self.assertIsNone(row['recorded_before_day'])
        self.assertFalse(row['prior_nonzero_and_opening_same_account_center'])

    def test_two_confirmed_versions_reference_one_native_posting(self):
        batch,jid=self.import_opening()
        other,jid2=self.import_opening('openings-v2')
        self.assertEqual(jid,jid2)
        self.assertNotEqual(batch['id'],other['id'])
        trace,s=self.traced()
        self.assertEqual(1,len(trace['opening_sources']))
        self.assertEqual(['openings-v1','openings-v2'],[x['layout'] for x in trace['opening_sources'][0]['sources']])
        self.assertEqual([False,True],[x['duplicate'] for x in trace['opening_sources'][0]['sources']])
        first=next(r for r in trace['opening_days'][0]['rows'] if r['account_id']==self.aid['3'])
        self.assertEqual('1234',first['opening_signed_movement']['cents'])
        self.assertEqual(1,len(first['opening_line_ids']))
        self.assertEqual(1,len(s['journals']))

    def test_opening_trace_reuses_export_acl_and_context(self):
        grants=[{'company_id':self.a['id'],'routine':routine,'action':action,'effect':'allow'}
            for routine,action in [('accounting.journals','read'),('accounting.journals','export'),('accounting.accounts','read')]]
        r=self.client.post('/api/users',json={'username':'opening-reader','password':'Opening-Sintetico-123!',
             'role':'custom','company_ids':[self.a['id']],'permissions':grants})
        self.assertEqual(201,r.status_code,r.text)
        uid=r.json()['id']
        with TestClient(self.app) as reader:
            login=reader.post('/api/login',json={'username':'opening-reader','password':'Opening-Sintetico-123!'})
            reader.headers['X-CSRF-Token']=login.json()['csrf_token']
            self.activate_accounting(client=reader)
            self.assertEqual(200,self.export_trace(client=reader).status_code)
            with self.core.db.transaction() as conn:
                conn.execute("UPDATE user_permissions SET effect='deny' WHERE user_id=? AND action='export'",(uid,))
            self.assertEqual(403,self.export_trace(client=reader).status_code)


class OpeningTraceTests(OpeningCases,existing.EcdSnapshotTests):
    pass


@unittest.skipUnless(pg.DSN,'Requires disposable PostgreSQL 17')
class PostgresOpeningTraceTests(pg.PostgresFixture,OpeningTraceTests):
    database_hash=pg.PostgresSalesTests.snapshot
