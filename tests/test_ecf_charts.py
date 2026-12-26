"""Public pinned ECF rows; no taxpayer information or official-program result."""
import json
import os
from pathlib import Path
import unittest
from fastapi.testclient import TestClient
from app.core import digest
from app.permissions import route_policy
from app.sped_generator.ecf_charts import CHARTS, CHART_SHA256, PATH, REVISION, extract_charts, review_chart
import test_ecf_references as base
import test_postgres_operational as pg

Q={'start':'2025-01-01','end':'2025-12-31','situation':'0','revision_id':REVISION,'sheet':'L100B'}
URL='/api/sped/ecf-reference-rows'

class ChartTests(unittest.TestCase):
    def test_source_identity_and_full_year_preserve_raw_codes_dates(self):
        chart=json.loads(PATH.read_text())
        self.assertEqual(CHART_SHA256,digest(chart))
        r=review_chart(Q)
        self.assertEqual('reviewed_reference_rows',r['status'])
        self.assertEqual({'outside':2075,'covers_interval':2004,'partial_interval':1},r['summary'])
        self.assertEqual(4080,len(r['rows']))
        self.assertEqual([2,'1.0.0.0.0.00.00','ATIVO GERAL','01012021','31122024','S',None,1,1],
                         chart['sheets']['L100B'][0])
        self.assertEqual('outside',r['rows'][0]['interval_status'])
        code=review_chart(Q|{'code':'1'})
        self.assertEqual(1,len(code['rows']))
        self.assertEqual(1,code['rows'][0]['source_cells'][0])
        self.assertEqual('01',code['rows'][0]['source_cells'][-1])
        self.assertEqual('covers_interval',code['rows'][0]['interval_status'])
        self.assertFalse(r['generates_ecf'])
        self.assertFalse(r['client_plan_materialized'])
        self.assertFalse(r['official_program_validated'])

    def test_special_period_and_cutoff_without_normal_2026_fallback(self):
        q=Q|{'start':'2026-01-01','end':'2026-11-30','situation':'1','event_date':'2026-11-30','sheet':'L300B'}
        r=review_chart(q)
        self.assertEqual({'outside':685,'covers_interval':623,'partial_interval':38},r['summary'])
        self.assertEqual([],r['overlapping_codes'])
        self.assertEqual('unresolved',review_chart(q|{'situation':'0','event_date':None})['status'])
        july=review_chart(q|{'start':'2026-07-01','end':'2026-07-31','event_date':'2026-07-31'})
        self.assertEqual({'outside':685,'covers_interval':661},july['summary'])
        with self.assertRaises(ValueError):
            extract_charts(b'not official bytes')

    def test_unknown_revision_sheet_code_and_modified_rows_do_not_fallback(self):
        for query in (Q|{'revision_id':'latest'},Q|{'sheet':'N620'},Q|{'code':['1','2']},Q|{'code':' 1'}):
            self.assertEqual('unresolved',review_chart(query)['status'])
        self.assertEqual([],review_chart(Q|{'code':'0000000001'})['rows'])
        chart=json.loads(PATH.read_text());chart['sheets']['L100B'][0][2]='ALTERADA'
        r=review_chart(Q,chart=chart)
        self.assertEqual('unresolved',r['status'])
        self.assertIn('CHART_PROVENANCE_MISMATCH',{w['code'] for w in r['warnings']})
        self.assertTrue(all(not w['blocking_export'] for w in r['warnings']))

    @unittest.skipUnless(os.getenv('ESCRITURA_ECF_REFERENCE_XLSX'),'Exact official workbook not supplied')
    def test_derive_examined_official_workbook_reproduces_all_cells(self):
        raw=Path(os.environ['ESCRITURA_ECF_REFERENCE_XLSX']).read_bytes()
        self.assertEqual(json.loads(PATH.read_text()),extract_charts(raw))
        self.assertEqual(CHART_SHA256,digest(extract_charts(raw)))


class ChartApiTests(base.EcfReferenceApiTests):
    def test_chart_api_auth_readonly_scope_and_determinism(self):
        with TestClient(self.app) as anonymous:
            self.assertEqual(401,anonymous.get(URL,params=Q).status_code)
        before=self.database_hash()
        first=self.client.get(URL,params=Q|{'code':'1'})
        self.assertEqual(200,first.status_code,first.text)
        self.assertEqual(first.content,self.client.get(URL,params=Q|{'code':'1'}).content)
        self.assertEqual('no-store',first.headers['cache-control'])
        self.assertIn('attachment',first.headers['content-disposition'])
        self.assertNotIn(self.a['tax_id'],first.text)
        self.assertEqual(before,self.database_hash())
        self.assertEqual((None,None,False),route_policy(URL,'GET',{},{},{}))
        self.assertNotEqual((None,None,False),route_policy(URL,'POST',{},{},{}))
        repeated=self.client.get(URL,params=list(Q.items())+[('code','1'),('code','2')]).json()
        self.assertEqual('unresolved',repeated['status'])


@unittest.skipUnless(pg.DSN,'Requires disposable PostgreSQL 17')
class PostgresChartApiTests(pg.PostgresFixture,ChartApiTests):
    database_hash=pg.PostgresSalesTests.snapshot
