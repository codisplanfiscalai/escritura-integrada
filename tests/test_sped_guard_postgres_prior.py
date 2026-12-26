"""Selected prior SPED trace/field-count regressions against real PostgreSQL."""
import base64
import unittest
from hashlib import sha256
import test_postgres_operational as pg
import test_sped_native_export as native
import test_sped_native_dates_situation_postgres as dates_pg
from test_sped_native_field_guard import malformed

class ApiFixture:
    for name in ('setUp','tearDown','scope','activate','create_company','source_batch'):
        locals()[name] = getattr(native.NativeExportApiTests, name)

@unittest.skipUnless(pg.DSN, 'Requires disposable PostgreSQL')
class PostgresSpedGuardTests(dates_pg.Fingerprint, ApiFixture, unittest.TestCase):
    for name in ('test_source_raw_sha256_resolves_cp1252_and_utf8_bom_in_http',
                 'test_export_context_csrf_and_option_guards'):
        locals()[name] = getattr(native.NativeExportApiTests, name)
    _record_cap = native.NativeExportApiTests.test_http_record_limit_preserves_original_hash_and_state
    def test_short_extended_and_record_cap_return_exact_raw_without_writes(self):
        endpoint = self.scope('/sped-generator/consolidation-export')
        valid = native.native_source(self.a['tax_id'])
        for extend in (False, True):
            with self.subTest(extended=extend):
                original, line = malformed(valid, extend)
                batch, _ = self.source_batch(original)
                self.assertIn('SPED_FIELD_COUNT', {issue['code'] for issue in batch['issues']})
                before = self.database_hash()
                for enabled in (False, True):
                    result = self.client.post(endpoint, json={
                        'period': '2026-11', 'import_id': batch['id'], 'consolidate_nfce': enabled})
                    self.assertEqual(200, result.status_code, result.text)
                    result = result.json()
                    self.assertFalse(result['consolidated'])
                    self.assertEqual([], result['trace'])
                    self.assertEqual(original, base64.b64decode(result['content_base64']))
                    self.assertEqual(sha256(original).hexdigest(), result['source_sha256'])
                    self.assertEqual(result['source_sha256'], result['result_sha256'])
                    if enabled:
                        self.assertRegex(result['warnings'][0], rf'SPED_FIELD_COUNT.*linha {line}')
                self.assertEqual(before, self.database_hash())
        self._record_cap()
