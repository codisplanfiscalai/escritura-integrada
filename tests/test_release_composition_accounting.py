"""Exercise the joined fiscal, posting, banking and reporting changes in one tenant."""
import io
import unittest
from pypdf import PdfReader
import test_release_composition_fiscal as fiscal
import test_business as business
import test_postgres_operational as pg
from test_fiscal_payment_allocations import declared


class AccountingCompositionTests(unittest.TestCase):
    for name in ('setUp', 'tearDown', 'scope', 'activate', 'create_company',
                 'document', 'journal', 'post', 'mode', 'sale', 'purchase',
                 'model', 'snapshot', 'direct'):
        locals()[name] = getattr(fiscal.ReleaseFiscalCompositionTests, name)
    bank = business.BusinessTests.bank

    def test_payment_read_posting_rateio_and_reports_remain_independent(self):
        doc = self.purchase('INTEGRADO', '100.00',
                            declared_document_fields=declared([('15', '100.00')]))
        root = '/fiscal-purchases-accounting'
        entries = {'entries': [{'document_id': doc['id'], 'version': doc['version']}]}
        intent = self.direct([doc], key='composition-accounting')
        before = self.snapshot()
        evidence = self.post(root + '/payments', entries)
        preview = self.post(root + '/preview', intent)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(10000, evidence['documents'][0]['total_cents'])
        self.assertEqual(10000, preview['journals'][0]['total_cents'])
        self.post(root + '/generate', intent)
        self.assertTrue(self.post(root + '/generate', intent)['duplicate'])
        self.assertEqual([], self.core.titles(self.a['id']))
        self.assertEqual(1, len(self.core.journals(self.a['id'])))

        trial = self.scope('/business-reports/trial-balance?start=2026-11-01&end=2026-11-30')
        movement = self.scope('/business-reports/bank-movements?start=2026-11-01&end=2026-11-30')
        before_report = self.client.get(trial).json()
        self.assertEqual(10000, before_report['totals']['debit_cents'])
        self.assertEqual(10000, before_report['totals']['credit_cents'])
        bank = self.bank()
        titles = [self.post('/titles', {'kind':'payable','description':'Título fictício',
                   'partner_name':'Parceiro fictício','issue_date':'2026-11-06',
                   'due_date':'2026-11-10','amount':amount}, 201) for amount in ('40.00','60.00')]
        path = f"/banks/{bank['id']}"
        suggested = self.client.get(self.scope(path + '/suggestions')).json()
        self.assertEqual({'allocation'}, {s['link_mode'] for s in suggested})
        applied = self.post(path + '/allocate', {'reason':'Fixture','idempotency_key':'joint-rateio',
            'allocations':[{'title_id':t['id'],'amount':a} for t,a in zip(titles, ('40.00','60.00'))]})
        self.assertEqual(0, applied['settlements_created'])
        self.assertEqual(10000, sum(t['balance_cents'] for t in self.core.titles(self.a['id'])))
        self.assertEqual(before_report, self.client.get(trial).json())
        self.assertEqual(-10000, self.client.get(movement).json()['totals']['net_movement_cents'])
        stable = self.snapshot()
        for url, title in ((trial,'BALANCETE'), (movement,'MOVIMENTAÇÃO BANCÁRIA')):
            pdf = self.client.get(url + '&format=pdf')
            self.assertEqual(200, pdf.status_code)
            body = ' '.join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
            self.assertIn(title, body.upper())
            self.assertIn('100,00',body)
        self.assertEqual(stable, self.snapshot())
        self.assertEqual([], self.core.journals(self.b['id']))


@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL 17')
class AccountingCompositionPG(pg.PostgresFixture, AccountingCompositionTests):
    snapshot = pg.PostgresSalesTests.snapshot
