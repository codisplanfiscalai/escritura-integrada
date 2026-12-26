"""Input shape guard, distinct from the operational derivative layout."""
import base64
import unittest

import test_sped_native_export as base


def malformed(raw, extend=False):
    lines = raw.splitlines(keepends=True)
    for index, record in enumerate(lines):
        if record.startswith(b'|C100|1|0||65|'):
            fields = record.rstrip(b'\r\n')[1:-1].split(b'|')
            fields = fields + [b'5,01'] if extend else fields[:-1]
            lines[index:index+1] = [b'\r\n', b'|' + b'|'.join(fields) + b'|\r\n']
            return b''.join(lines), index + 2
    raise AssertionError('Missing synthetic C100')


class FieldGuardTests(unittest.TestCase):
    def test_short_and_extended_c100_preserve_source_and_flag_line(self):
        for extend in (False, True):
            with self.subTest(extended=extend):
                source, line = malformed(base.native_source(), extend)
                reverted = base.export(source, enabled=True)
                self.assertFalse(reverted['consolidated'])
                self.assertEqual(source,reverted['payload'])
                self.assertEqual([],reverted['trace'])
                self.assertIn('SPED_FIELD_COUNT',reverted['warnings'][0])
                self.assertIn(f'linha {line}',reverted['warnings'][0])
                self.assertEqual([],base.export(source,enabled=False)['warnings'])


class FieldGuardHttpTests(unittest.TestCase):
    for name in ('setUp','tearDown','scope','activate','create_company','database_hash','source_batch'):
        locals()[name] = getattr(base.NativeExportApiTests,name)

    def test_preview_source_export_keeps_the_bad_row_byte_for_byte(self):
        raw, line = malformed(base.native_source(self.a['tax_id']))
        batch, _ = self.source_batch(raw)
        self.assertIn('SPED_FIELD_COUNT',{i['code'] for i in batch['issues']})
        before = self.database_hash()
        endpoint = self.scope('/sped-generator/consolidation-export')
        response = self.client.post(endpoint,json={'period':'2026-11','import_id':batch['id'],'consolidate_nfce':True})
        self.assertEqual(200,response.status_code,response.text)
        result = response.json()
        self.assertFalse(result['consolidated'])
        self.assertEqual([],result['trace'])
        self.assertEqual(raw,base64.b64decode(result['content_base64']))
        self.assertEqual(result['source_sha256'],result['result_sha256'])
        self.assertRegex(result['warnings'][0],rf'SPED_FIELD_COUNT.*linha {line}')
        self.assertEqual(before,self.database_hash())
