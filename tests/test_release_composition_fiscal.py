"""Cross-surface smoke on the same temporary application and synthetic company."""
import unittest

from fastapi.testclient import TestClient
import test_direct_fiscal_accounting as direct
from test_fiscal_payment_allocations import declared

ROOT = '/fiscal-purchases-accounting'


class ReleaseFiscalCompositionTests(unittest.TestCase):
    for _name in ('setUp', 'tearDown', 'scope', 'activate', 'create_company',
                  'document', 'journal', 'post', 'mode', 'sale', 'purchase',
                  'model', 'snapshot', 'direct'):
        locals()[_name] = getattr(direct.DirectFiscalAccountingTests, _name)
    del _name

    def test_health_payment_evidence_and_contributions_use_same_app_without_mutation(self):
        doc = self.purchase('COMPOSICAO', '100.00',
                            declared_document_fields=declared([('15', '100.00')]))
        entries = {'entries': [{'document_id': doc['id'], 'version': doc['version']}]}
        intent = self.direct([doc], key='composition-explicit')
        evidence = self.scope('/sped-generator/contributions-snapshot?period=2026-11')
        before = self.snapshot()
        with TestClient(self.app) as anonymous:
            self.assertEqual(200, anonymous.get('/api/health').status_code)
            self.assertEqual(401, anonymous.post(self.scope(ROOT + '/payments'), json=entries).status_code)
        snapshot = self.client.get(evidence)
        self.assertEqual(200, snapshot.status_code, snapshot.text)
        preview = self.post(ROOT + '/preview', intent)
        row, = self.post(ROOT + '/payments', entries)['documents']
        self.assertEqual((10000, False), (row['total_cents'], row['settlement_verified']))
        self.assertIsNone(row['payments'][0]['declared_ind_pag'])
        self.assertEqual(snapshot.content, self.client.get(evidence).content)
        self.assertEqual(preview, self.post(ROOT + '/preview', intent))
        self.assertEqual(before, self.snapshot())
        self.assertEqual([], self.core.titles(self.a['id']))
