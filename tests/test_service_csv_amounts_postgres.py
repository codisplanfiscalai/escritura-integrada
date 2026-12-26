"""Verify the actual PostgreSQL service report through authenticated HTTP."""
import csv
from io import StringIO
import unittest

from test_postgres_operational import DSN, PostgresFixture
import test_service_csv_amounts as original


@unittest.skipUnless(DSN, 'Requer PostgreSQL 17 de teste')
class PostgresServiceCsvAmountTests(PostgresFixture, original.ServiceCsvAmountTests):
    """Reuse the HTTP case, asserting a real PostgreSQL backend and stable downloads."""

    def setUp(self):
        super().setUp()
        self.assertEqual('postgresql', self.core.db.backend)

    def test_export_is_repeatable_and_period_specific(self):
        self.test_correction_csv_keeps_negative_amounts_and_escapes_text()
        def download(period):
            r = self.client.get(self.scope(
                '/service-books/reports/reconciliation?period=' + period + '&format=csv'))
            self.assertEqual(200, r.status_code, r.text)
            self.assertEqual('no-store', r.headers['cache-control'])
            self.assertIn(period + '.csv', r.headers['content-disposition'])
            self.assertTrue(r.content.startswith(b'\xef\xbb\xbf'))
            row, = csv.DictReader(StringIO(r.content.decode('utf-8-sig')), delimiter=';')
            return r.content, row
        dec, negative = download('2026-12')
        _, positive = download('2026-11')
        self.assertEqual('100,00', positive['Contábil'])
        self.assertEqual('2,00', positive['ISS retido'])
        self.assertEqual('-100,00', negative['Contábil'])
        self.assertEqual('-2,00', negative['ISS retido'])
        self.assertEqual(dec, download('2026-12')[0])
