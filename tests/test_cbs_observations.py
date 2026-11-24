"""Synthetic observation registry, no database, HTTP client or fiscal connection."""
from copy import deepcopy
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app.cbs_observations import register_observations
from test_cbs_returns import context, payload


def attempt(query='debito', *, data=None, ctx=None, **changes):
    declared = context(query)
    declared['coverage'].update(evidence_ref='synthetic/request-log/1', mode='bounded_incremental')
    if ctx:
        declared.update(ctx)
    return dict(raw=json.dumps(data if data is not None else payload(query)).encode(),
                context=declared, outcome='received', source_ref='synthetic/local-file') | changes


class CbsObservationTests(unittest.TestCase):
    def assert_unverified(self, register):
        for flag in ('coverage_complete', 'complete_official_base', 'source_authenticity_verified',
                     'fiscal_calculation_created', 'accounting_created', 'final_balance_calculated', 'transmitted'):
            self.assertIs(register[flag], False)
        for row in register['positions']:
            self.assertIsNone(row['selected'])
            self.assertFalse(row['effective_position_verified'])

    def test_two_flows_exact_bytes_provenance_and_separate_credit_stages(self):
        deb = attempt();credit = attempt('credito', data=payload('credito', documento=91, chave='NFS-e-SYNTHETIC'))
        result = register_observations([deb, credit]);self.assert_unverified(result)
        self.assertEqual(2, len(result['artifacts']));self.assertEqual(2, len(result['positions']))
        for a in (deb, credit):
            arc = next(x for x in result['artifacts'] if x['raw_sha256'] == sha256(a['raw']).hexdigest())
            self.assertEqual(a['raw'], arc['raw_bytes']);self.assertEqual('accepted_offline', arc['status'])
            self.assertEqual('98765432000190', arc['metadata']['niConsumidor'])
            self.assertEqual('12345678', arc['metadata']['ni'])
            self.assertEqual('2026-11-22T00:00:00Z', arc['metadata']['geradoEm'])
            self.assertEqual('synthetic/local-file', arc['source_ref'])
        fields = next(a for a in result['artifacts'] if a['declared_scope']['query'] == 'credito')['positions'][0]['monetary']
        self.assertEqual(['30.00', '10.00', '20.00', '12.00', '8.00'], [fields[k]['value'] for k in (
            'cbs.apurado', 'cbs.apropriacao.aApropriar', 'cbs.apropriacao.apropriado',
            'cbs.apropriacao.utilizacao.utilizado', 'cbs.apropriacao.utilizacao.naoUtilizado.saldoCredor')])

    def test_exact_replay_and_later_receipt_are_distinct_from_fiscal_update(self):
        a = attempt();one = register_observations([a])
        self.assertEqual(one, register_observations([a, deepcopy(a)]))
        later = deepcopy(a);later['context']['observed_at'] = '2026-11-23T12:00:00Z'
        result = register_observations([later, a])
        self.assertEqual((2, 1, 1), tuple(len(result[k]) for k in ('receipts', 'artifacts', 'positions')))
        self.assertEqual(one['artifacts'], result['artifacts'])
        self.assertEqual(result, register_observations([a, later]));self.assert_unverified(result)

    def test_older_return_received_late_preserves_both_and_selects_neither(self):
        newer = attempt(data=payload(atualizacao='2026-11-22T01:00:00Z'))
        older = attempt(ctx={'observed_at': '2026-11-23T01:00:00Z'})
        result = register_observations([newer, older]);self.assert_unverified(result)
        self.assertEqual(2, len(result['artifacts']));self.assertEqual(2, len(result['positions'][0]['evidence']))
        self.assertIn('MULTIPLE_UPDATES_NO_PRECEDENCE_ASSERTED', result['positions'][0]['issues'])
        self.assertEqual(result, register_observations([older, newer]))

    def test_newer_file_generation_does_not_prove_newer_document(self):
        newer = attempt(data=payload(atualizacao='2026-11-22T01:00:00Z'))
        data = payload();data['geradoEm'] = '2026-11-23T01:00:00Z'
        delayed = attempt(data=data, ctx={'observed_at': '2026-11-23T02:00:00Z'})
        result = register_observations([newer, delayed])
        self.assertEqual(2, len(result['positions'][0]['evidence']));self.assert_unverified(result)

    def test_tie_and_incompatible_identity_are_conflicts_not_tie_breakers(self):
        for other, issue in [(attempt(data=payload(cbs={'apurado': 99, 'saldoDevedor': 1})), 'SAME_UPDATE_CONFLICT_OR_TIE'),
                             (attempt(data=payload(emissao='2026-11-03T00:00:00Z')), 'SAME_KEY_INCOMPATIBLE_IDENTITY')]:
            with self.subTest(issue=issue):
                result = register_observations([attempt(), other]);row = result['positions'][0]
                self.assertEqual('conflict', row['status']);self.assertIn(issue, row['issues'])
                self.assert_unverified(result)

    def test_exact_scope_window_and_consumer_not_collapsed_even_same_bytes(self):
        a = attempt()
        changed = deepcopy(a);changed['context']['coverage']['start'] = '2026-11-16T00:00:00Z'
        result = register_observations([a, changed])
        self.assertEqual(2, len(result['positions']));self.assertEqual(2, len(result['artifacts']))
        self.assertIn('SAME_BYTES_DIFFERENT_DECLARED_SCOPE', result['issues'])
        changed = deepcopy(a);changed['context']['environment'] = 'piloto-producao-restrita'
        self.assertEqual(2, len(register_observations([a, changed])['positions']))

    def test_coverage_absent_invalid_or_declared_complete_never_proves_continuity(self):
        windows = [None, {}, {'start': '2026-11-22T00:00:00Z', 'end': '2026-11-15T00:00:00Z'},
                   {'start': 'bad', 'end': 'bad'}, {'status': 'complete', 'continuity_proven': True}]
        for window in windows:
            with self.subTest(window=window):
                result = register_observations([attempt(ctx={'coverage': window})]);self.assert_unverified(result)
                self.assertEqual('accepted_offline', result['artifacts'][0]['status'])
                cov = result['artifacts'][0]['coverage'];self.assertEqual(window, cov['declared'])
                self.assertNotEqual('declared', cov['status']);self.assertFalse(cov['coverage_complete'])
        self.assertEqual('declared', register_observations([attempt()])['artifacts'][0]['coverage']['status'])

    def test_declared_gap_and_month_fallback_are_explicit_not_reconstructed(self):
        for mode, expected in [('bounded_incremental', 'DECLARED_INCREMENTAL_WINDOW'), ('current_month', 'DECLARED_CURRENT_MONTH_ONLY')]:
            window = dict(start='2026-11-15T00:00:00Z', end='2026-11-22T12:00:00Z',
                          last_completed_at='2026-11-01T00:00:00Z', mode=mode, evidence_ref='synthetic/log')
            result = register_observations([attempt(ctx={'coverage': window})])
            cov = result['artifacts'][0]['coverage'];self.assertIn('DECLARED_WINDOW_GAP', cov['issues'])
            self.assertIn(expected, cov['issues']);self.assert_unverified(result)

    def test_empty_delta_never_removes_previous_document_or_creates_zero(self):
        empty = payload();empty['apuracao'] = []
        prior = register_observations([attempt()])
        result = register_observations([attempt(), attempt(data=empty)])
        self.assertEqual(prior['positions'], result['positions'])
        self.assertEqual(2, len(result['artifacts']));self.assertEqual(1, sum(len(a['positions']) for a in result['artifacts']))
        self.assertEqual([], register_observations([attempt(data=empty)])['positions'])
        self.assert_unverified(result)

    def test_error_missing_expired_and_bad_bytes_retain_prior_evidence(self):
        prior = attempt();failures = [attempt(raw=None, outcome=o) for o in ('error', 'missing', 'expired')]
        broken = attempt(raw=b'{malformed-synthetic-json')
        result = register_observations([prior, *failures, broken])
        self.assertEqual(register_observations([prior])['positions'], result['positions'])
        self.assertEqual(5, len(result['receipts']));bad = next(a for a in result['artifacts'] if a['status'] == 'not_accepted')
        self.assertEqual(broken['raw'], bad['raw_bytes']);self.assertEqual('invalid', bad['normalizer_status'])
        self.assert_unverified(result)

    def test_revision_scope_and_taxpayer_divergence_cannot_forge_acceptance(self):
        prior = attempt()
        for ctx, status in [({'version': '1.4'}, 'unsupported_version'), ({'ni': '87654321'}, 'invalid'),
                            ({'niConsumidor': '11111111111'}, 'invalid'), ({'ticket': 'other'}, 'invalid')]:
            result = register_observations([prior, attempt(ctx=ctx)])
            self.assertEqual(2, len(result['artifacts']))
            self.assertEqual([status], [a['normalizer_status'] for a in result['artifacts'] if a['status'] == 'not_accepted'])
            self.assertEqual(register_observations([prior])['positions'], result['positions'])

    def test_taxpayer_consumer_pa_origin_and_flow_remain_distinct(self):
        items = [attempt(), attempt('credito'), attempt(data=payload(origem=20))]
        other = payload();other['apuracao'][0]['pa'] = '10/2026';items.append(attempt(data=other))
        other = payload();other['niConsumidor'] = '12345678909';items.append(attempt(data=other))
        other = payload();other['ni'] = '87654321';items.append(attempt(data=other, ctx={'ni': '87654321'}))
        result = register_observations(items);self.assertEqual(6, len(result['positions']));self.assert_unverified(result)

    def test_duplicate_rows_are_preserved_with_diagnostic(self):
        data = payload();data['apuracao'][0]['debitos'] *= 2
        result = register_observations([attempt(data=data)])
        self.assertEqual(2, len(result['artifacts'][0]['positions']))
        self.assertEqual(2, len(result['positions'][0]['evidence']))
        self.assertIn('DUPLICATE_LOGICAL_POSITION_IN_RETURN', result['positions'][0]['issues'])

    def test_optional_omitted_zero_is_not_an_absent_document(self):
        omitted = attempt();data = payload();data['apuracao'][0]['debitos'][0]['cbs']['suspenso'] = 0
        result = register_observations([omitted, attempt(data=data)])
        fields = [a['positions'][0]['monetary']['cbs.suspenso'] for a in result['artifacts']]
        self.assertEqual({'0.00'}, {f['value'] for f in fields});self.assertEqual({True, False}, {f['present'] for f in fields})
        self.assertEqual([], register_observations([])['positions']);self.assert_unverified(result)

    def test_no_authority_from_a_source_reference_or_complete_boolean(self):
        result = register_observations([attempt(source_ref=None)])
        self.assertIn('SOURCE_REFERENCE_NOT_PROVIDED', result['artifacts'][0]['issues']);self.assert_unverified(result)
        self.assertFalse(result['artifacts'][0]['source_authenticity_verified'])

    def test_invalid_controls_and_resource_limits_fail_without_partial_output(self):
        a = attempt();before = deepcopy(a)
        for value in [a | {'status': 'valid'}, a | {'outcome': []}, a | {'raw': 'text'},
                      a | {'raw': None}, a | {'context': a['context'] | {'authority_verified': True}}]:
            with self.assertRaises(ValueError):register_observations([value])
        for limit, value in [('MAX_ATTEMPTS', 0), ('MAX_TOTAL_BYTES', 1), ('MAX_TOTAL_ROWS', 0), ('MAX_CONTROL_BYTES', 1)]:
            with patch('app.cbs_observations.'+limit, value), self.assertRaises(ValueError):register_observations([a])
        self.assertEqual(before, a)

    def test_pinned_schema_corruption_is_not_accepted(self):
        with patch('pathlib.Path.read_bytes', return_value=b'corrupt-synthetic-schema'):
            result = register_observations([attempt()])
        self.assertEqual('not_accepted', result['artifacts'][0]['status']);self.assertEqual([], result['positions'])
        self.assertEqual(attempt()['raw'], result['artifacts'][0]['raw_bytes'])

    def test_input_output_isolation_no_network_database_writes_and_determinism(self):
        items = [attempt(), attempt('credito'), attempt(raw=None, outcome='missing')];before = deepcopy(items)
        with patch('socket.socket', side_effect=AssertionError('no network')), patch('sqlite3.connect', side_effect=AssertionError('no DB')), patch('pathlib.Path.write_bytes', side_effect=AssertionError('no writes')):
            expected = register_observations(items)
            for values in permutations(items):self.assertEqual(expected, register_observations(list(values)))
        self.assertEqual(before, items)
        expected['receipts'][0]['context']['ni'] = 'mutated-output'
        self.assertEqual(before, items);self.assertNotEqual(expected, register_observations(items))

    def test_original_fixtures_and_checkpoint_sources_are_not_modified(self):
        paths = list(Path('tests/fixtures/cbs_returns').glob('*.json')) + list(Path('app/cbs_reference').glob('*.json'))
        before = {p: sha256(p.read_bytes()).hexdigest() for p in paths}
        register_observations([attempt(), attempt('credito')])
        self.assertEqual(before, {p: sha256(p.read_bytes()).hexdigest() for p in paths})

    def test_reproducible_offline_report_preserves_fixture_hashes(self):
        import os
        import subprocess
        import sys
        folder = Path('tests/fixtures/cbs_returns')
        before = {str(p): sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
        command = [sys.executable, '-m', 'scripts.probe_cbs_observations']
        one = subprocess.check_output(command, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        two = subprocess.check_output(command, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(one, two);result = json.loads(one)
        self.assertEqual((3, 2, 2), tuple(len(result[k]) for k in ('receipts', 'artifacts', 'positions')))
        self.assertTrue(all('raw_bytes' not in a and a['raw_byte_count'] > 0 for a in result['artifacts']))
        self.assert_unverified(result)
        self.assertEqual(before, {str(p): sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()})


if __name__ == '__main__':
    unittest.main()
