"""PDF do balancete completo com contas sintéticas sem filhas no recorte."""
from io import BytesIO
import unittest

from pypdf import PdfReader
from app.trial_balance_pdf import trial_balance_pdf


class TrialBalancePdfChunkTests(unittest.TestCase):
    def test_full_plan_synthetic_siblings_do_not_repeat_header_per_row(self):
        rows = [
            {'access_code': str(i), 'classifier': f'9.{i:04d}', 'account_name': f'SINTETICA-{i:04d}',
             'analytical': False, 'depth': 0, 'opening_cents': 0, 'debit_cents': 0,
             'credit_cents': 0, 'closing_cents': 0}
            for i in range(1, 422)
        ]
        rows[201]['depth'] = 1
        rows[201]['analytical'] = True
        rows[201]['debit_cents'] = rows[201]['closing_cents'] = 12345
        data, content_type = trial_balance_pdf(
            {'start': '2026-11-01', 'end': '2026-11-30', 'filters': {'activity': 'all'},
             'rows': rows, 'totals': {'opening_cents': 0, 'debit_cents': 12345,
                                     'credit_cents': 0, 'closing_cents': 12345}},
            first_page=97,
        )
        self.assertEqual('application/pdf', content_type)
        pages = [p.extract_text() for p in PdfReader(BytesIO(data)).pages]
        text = '\n'.join(pages)
        for i in range(1, 422):
            self.assertEqual(1, text.count(f'SINTETICA-{i:04d}'), i)
        for contents in pages:
            self.assertEqual('SINTETICA-' in contents, 'Classificador' in contents)
            self.assertLessEqual(contents.count('Classificador'), 1)
        for page, contents in enumerate(pages, 97):
            self.assertIn(f'Folha: {page:05d}', contents)
        self.assertIn('123,45', text)
        self.assertIn('Totais do escopo consultado', text)


import test_core as base


class TrialBalancePdfChunkHttpTests(unittest.TestCase):
    for name in ('setUp', 'tearDown', 'scope', 'activate', 'create_company', 'journal'):
        locals()[name] = getattr(base.CoreApiTests, name)

    def test_all_accounts_pdf_preserves_scope_and_postings(self):
        with self.core.db.transaction() as conn:
            conn.executemany(
                'INSERT INTO accounts(company_id,access_code,classifier,name,nature,analytical,active,requires_cost_center)'
                ' VALUES(?,?,?,?,?,0,1,0)',
                [(self.a['id'], f'S{i}', f'9.{i:04d}', f'SINTETICA-{i:04d}', 'debit') for i in range(1, 422)],
            )
        posted = self.client.post(self.scope('/journals'), json=self.journal())
        self.assertEqual(201, posted.status_code)
        url = self.scope('/business-reports/trial-balance?start=2026-11-01&end=2026-11-30')
        active = self.client.get(url).json()
        self.assertFalse(any(row['account_name'].startswith('SINTETICA-') for row in active['rows']))
        all_accounts = self.client.get(url + '&activity=all').json()
        self.assertEqual(active['totals'], all_accounts['totals'])
        result = self.client.get(url + '&activity=all&format=pdf')
        self.assertEqual(200, result.status_code)
        self.assertTrue(result.headers['content-type'].startswith('application/pdf'))
        pages = PdfReader(BytesIO(result.content)).pages
        text = '\n'.join(page.extract_text() for page in pages)
        for i in range(1, 422):
            self.assertEqual(1, text.count(f'SINTETICA-{i:04d}'))
        self.assertIn('123,45', text)
        self.assertEqual(all_accounts, self.client.get(url + '&activity=all').json())
