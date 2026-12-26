"""Offline subprocess tests, with synthetic 1100/1500 lines."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'scripts/conferir_origem_creditos_efd.py'


def row(reg='1100', pa='032026', origin='02', predecessor='00000000000001', code='101',
        amounts=None):
    if amounts is None:
        amounts = ['0,00'] * 13
    return ('|' + '|'.join([reg, pa, origin, predecessor, code, *amounts]) + '|').encode()


class CreditOriginCliTests(unittest.TestCase):
    def check(self, data, exit_code):
        with tempfile.TemporaryDirectory() as folder:
            txt = Path(folder) / 'synthetic.txt'
            txt.write_bytes(data)
            process = subprocess.run([sys.executable, str(CLI), str(txt)], check=False,
                                     capture_output=True, timeout=15)
            self.assertEqual(exit_code, process.returncode, process.stderr)
            self.assertEqual(data, txt.read_bytes())
            self.assertNotIn(b'00000000000001', process.stdout)
            return json.loads(process.stdout)

    def test_manual_contradiction_reports_line_without_rewriting(self):
        data = b'|0000|other fields ignored|\r\n' + row(origin='01')
        result = self.check(data, 1)
        self.assertEqual([{'line': 2, 'record': '1100', 'code': 'OWN_CREDIT_WITH_PREDECESSOR'}],
                         result['issues'])
        for field in ('official_validation', 'receipt_verified', 'balance_verified'):
            self.assertFalse(result[field])

    def test_separation_of_tax_origin_predecessor_period_and_code(self):
        data = b'\xef\xbb\xbf' + b'\r\n'.join([row(), row(reg='1500'), row(origin='01', predecessor=''),
            row(predecessor='00000000000002'), row(pa='042026'), row(code='001')])
        result = self.check(data, 0)
        self.assertEqual({'1100': 5, '1500': 1}, result['examined'])
        self.assertEqual([], result['issues'])

    def test_duplicate_reports_first_line(self):
        result = self.check(b'\n'.join([row(), b'', row()]), 1)
        self.assertEqual([{'line': 3, 'record': '1100', 'code': 'REPEATED_IDENTITY_IN_SAME_TXT',
                           'first_line': 1}], result['issues'])

    def test_issues_do_not_invent_origin_or_parse_money(self):
        cases = [(row(predecessor=''), 'SUCCESSION_REQUIRES_PREDECESSOR_FORMAT'),
                 (row(origin='99'), 'UNKNOWN_CREDIT_ORIGIN'),
                 (row(pa='132026'), 'INVALID_ORIGINAL_PERIOD'),
                 (row(code='1'), 'INVALID_CREDIT_CODE_FORMAT'),
                 (row(amounts=['0'] * 12), 'FIELD_COUNT'),
                 (b' ' + row(), 'RECORD_FORMAT')]
        for data, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(expected, self.check(data, 1)['issues'][0]['code'])
        self.assertEqual([], self.check(row(amounts=['não interpretado'] * 13), 0)['issues'])

    def test_no_target_does_not_claim_file_validation(self):
        result = self.check(b'|0000|nao e prova|\n|11001|linha fora do escopo|', 2)
        self.assertEqual({'1100': 0, '1500': 0}, result['examined'])

    def test_read_is_bounded(self):
        self.assertEqual({'error': 'SOURCE_TOO_LARGE'}, self.check(b' ' * (32 * 1024 * 1024 + 1), 2))

    def test_large_issue_set_has_explicit_truncation(self):
        r = self.check(b'\n'.join([row(origin='01')] * 1200), 1)
        self.assertTrue(r['issues_truncated'])
        self.assertEqual(1200, r['issue_count'])
        self.assertEqual(1000, len(r['issues']))
