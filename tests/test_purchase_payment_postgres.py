"""Payment evidence over authenticated HTTP with real disposable PostgreSQL."""
import unittest
import test_postgres_operational as pg
from test_postgres_operational import DSN, PostgresFixture
import test_fiscal_payment_allocations as allocation
from test_fiscal_payment_allocations import declared
import test_fiscal_payment_legacy_sources as retained

ROOT = '/fiscal-purchases-accounting'


class HttpHarness(unittest.TestCase):
    setUp = allocation.FiscalPaymentAllocationTests.setUp


@unittest.skipUnless(DSN, 'Requires disposable PostgreSQL 17')
class PurchasePaymentPostgresTests(PostgresFixture, HttpHarness):
    for _name in ('tearDown', 'scope', 'activate', 'create_company', 'document',
                  'journal', 'post', 'mode', 'sale', 'purchase', 'model',
                  'operator', 'payload', 'direct'):
        locals()[_name] = getattr(allocation.FiscalPaymentAllocationTests, _name)
    del _name
    xml = retained.LegacyPaymentSourcesTests.xml
    legacy = retained.LegacyPaymentSourcesTests.legacy
    snapshot = pg.PostgresSalesTests.snapshot
    test_terms_no_mutation = allocation.FiscalPaymentAllocationTests.test_incoming_declared_terms_are_read_only_not_settlement_or_rateio
    test_retained_xml = retained.LegacyPaymentSourcesTests.test_incoming_fallback_reads_original_purchase_without_creating_entries

    def setUp(self):
        # PostgresFixture calls the next setUp; provide the real HTTP harness.
        super().setUp()
        self.assertEqual('postgresql', self.core.db.backend)

    def test_lookup_does_not_change_direct_preview_or_duplicate_posting(self):
        doc = self.purchase('PG-PAY', '100.00',
                            declared_document_fields=declared([('01', '100.00')]))
        selection = {'entries': [{'document_id': doc['id'], 'version': doc['version']}]}
        intent = self.direct([doc], key='pg-direct-pay')
        before = self.snapshot()
        preview = self.post(ROOT + '/preview', intent)
        payment = self.post(ROOT + '/payments', selection)['documents'][0]
        self.assertFalse(payment['settlement_verified'])
        self.assertIsNone(payment['payments'][0]['declared_ind_pag'])
        self.assertEqual(preview, self.post(ROOT + '/preview', intent))
        self.assertEqual(before, self.snapshot())
        result = self.post(ROOT + '/generate', intent)
        self.assertEqual(1, result['created_count'])
        journal, = result['journals']
        self.assertEqual(10000, journal['total_cents'])
        after = self.snapshot()
        self.assertTrue(self.post(ROOT + '/generate', intent)['duplicate'])
        self.assertEqual(after, self.snapshot())
        self.assertEqual([], self.core.titles(self.a['id']))
