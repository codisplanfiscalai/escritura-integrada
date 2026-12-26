"""Mesmo caso de balancete com duas correções locais e bancos diferentes."""
from io import BytesIO
import json
import os
import unittest

from pypdf import PdfReader
from tests import test_core
from tests.test_postgres_operational import PostgresFixture


class BalanceCombinedTests(unittest.TestCase):
    for name in ('setUp','tearDown','scope','activate','create_company','journal'):
        locals()[name] = getattr(test_core.CoreApiTests, name)

    def test_full_pdf_and_compact_group_use_same_posting(self):
        cid = self.a['id']
        analytic = self.aid['3']
        with self.core.db.transaction() as conn:
            conn.execute(
                "INSERT INTO account_plan_properties(company_id,properties_json,extras_json) VALUES(?,?,'{}')"
                " ON CONFLICT(company_id) DO UPDATE SET properties_json=excluded.properties_json",
                (cid, json.dumps({'mask':'#.#.##.##.##.##'})),
            )
            conn.execute("UPDATE accounts SET classifier=?,name=? WHERE id=?",
                         ('9.1.01.01.01.00','FILHA PONTUADA DO GRUPO',analytic))
            sql = ("INSERT INTO accounts(company_id,access_code,classifier,name,nature,analytical,active,requires_cost_center)"
                   " VALUES(?,?,?,?,?,0,1,0)")
            conn.executemany(sql,[(cid,f'BS{i}',f'8.{i:04d}',f'IRMA-SINTETICA-{i:04d}','debit') for i in range(1,422)])
            conn.execute(sql,(cid,'BSP','910101','GRUPO PAI COMPACTO','debit'))
            parent = conn.execute("SELECT id FROM accounts WHERE company_id=? AND access_code='BSP'",(cid,)).fetchone()['id']
        journal = self.client.post(self.scope('/journals'),json=self.journal())
        self.assertEqual(201,journal.status_code,journal.text)
        url = self.scope('/business-reports/trial-balance?start=2026-11-01&end=2026-11-30')
        def json_result(suffix):
            response = self.client.get(url + suffix)
            self.assertEqual(200,response.status_code,response.text)
            return response.json()
        just_group = f'&account_ids={parent}'
        full = json_result('&activity=all')
        restricted = json_result(just_group)
        overlap = json_result(just_group + f',{analytic}')
        self.assertEqual(restricted['rows'],overlap['rows'])
        self.assertEqual(restricted['totals'],overlap['totals'])
        self.assertEqual(restricted['totals']['debit_cents'],12345)
        self.assertEqual(restricted['totals']['credit_cents'],0)
        self.assertEqual([analytic],[r['account_id'] for r in restricted['rows'] if r['analytical']])
        self.assertEqual(12345,next(r['closing_cents'] for r in restricted['rows'] if r['account_id']==parent))
        self.assertEqual(full['totals'],json_result('')['totals'])
        for suffix, wanted_siblings in (('&activity=all',True),(just_group,False)):
            pdf = self.client.get(url + suffix + '&format=pdf')
            self.assertEqual(200,pdf.status_code)
            text = '\n'.join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
            self.assertIn('GRUPO PAI COMPACTO',text)
            self.assertIn('FILHA PONTUADA',text)
            self.assertIn('123,45',text)
            self.assertEqual(421 if wanted_siblings else 0,text.count('IRMA-SINTETICA-'))
        self.assertEqual(full,json_result('&activity=all'))


@unittest.skipUnless(os.environ.get('ESCRITURA_POSTGRES_TEST_DSN'),'Requires disposable PostgreSQL 17')
class PostgresBalanceCombinedTests(PostgresFixture,BalanceCombinedTests):
    pass
