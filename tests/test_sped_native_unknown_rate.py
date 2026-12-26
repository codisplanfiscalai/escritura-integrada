"""Preserve an undeclared C190 ICMS rate in an imported EFD."""
import base64
import unittest

import test_sped_native_export as native


def source_with_unknown_and_zero_rates(tax_id=native.TAX_ID):
    source = native.native_source(tax_id)
    source = source.replace(b'|C190|000|5102|18,00|10,00|', b'|C190|000|5102||10,00|')
    return source.replace(b'|C190|000|5102|18,00|20,00|', b'|C190|000|5102|0,00|20,00|')


class NativeUnknownRateTests(unittest.TestCase):
    def test_unknown_icms_rate_is_not_merged_with_explicit_zero(self):
        source = source_with_unknown_and_zero_rates()
        result = native.export(source, enabled=True)
        self.assertTrue(result['consolidated'])
        self.assertEqual([['', '10,00'], ['0,00', '20,00']],
                         [r[3:5] for r in native.records(result['payload'], 'C190') if r[2] == '5102'])
        self.assertEqual(2, len(result['trace'][0]['members']))
        self.assertIn('Alíquota de ICMS ausente', ' '.join(result['warnings']))
        self.assertEqual(source, native.export(source, enabled=False)['payload'])


class NativeUnknownRateApiTests(unittest.TestCase):
    setUp = native.NativeExportApiTests.setUp
    tearDown = native.NativeExportApiTests.tearDown
    scope = native.NativeExportApiTests.scope
    activate = native.NativeExportApiTests.activate
    create_company = native.NativeExportApiTests.create_company
    database_hash = native.NativeExportApiTests.database_hash
    source_batch = native.NativeExportApiTests.source_batch

    def test_imported_efd_keeps_missing_icms_rate_separate_from_zero(self):
        batch, raw = self.source_batch(source_with_unknown_and_zero_rates(self.a['tax_id']))
        self.assertTrue(batch['can_confirm'], batch['issues'])
        before = self.database_hash()
        endpoint = self.scope('/sped-generator/consolidation-export')
        body = {'period': '2026-11', 'import_id': batch['id']}
        enabled = self.client.post(endpoint, json=body | {'consolidate_nfce': True})
        self.assertEqual(200, enabled.status_code, enabled.text)
        result = enabled.json()
        self.assertTrue(result['consolidated'])
        self.assertEqual([['', '10,00'], ['0,00', '20,00']],
                         [r[3:5] for r in native.records(base64.b64decode(result['content_base64']), 'C190') if r[2] == '5102'])
        self.assertIn('Alíquota de ICMS ausente', ' '.join(result['warnings']))
        disabled = self.client.post(endpoint, json=body)
        self.assertEqual(200, disabled.status_code, disabled.text)
        self.assertEqual(raw, base64.b64decode(disabled.json()['content_base64']))
        self.assertEqual(before, self.database_hash())
