import unittest
from unittest.mock import patch

from scripts.ci.validation_evidence import find, verify


class ValidationEvidenceTests(unittest.TestCase):
    trigger, base, source, prepared, head, tree = (char * 40 for char in '12345a')

    def fixture(self):
        from unittest.mock import Mock

        gh = Mock(base='/repos/example/app')
        pr = {'number': 10, 'merged_at': '2026-01-01', 'merge_commit_sha': self.trigger,
              'head': {'sha': self.head, 'repo': {'id': 42}}, 'base': {'ref': 'develop'}}
        run = {'id': 11, 'head_sha': self.head, 'conclusion': 'success', 'pull_requests': [{
            'number': 10, 'head': pr['head'], 'base': {'ref': 'develop', 'sha': self.base},
        }]}
        artifacts = [{'name': name, 'expired': False} for name in ('pr-validation', 'linux-report', 'browser-evidence')]
        gh.request.side_effect = [{'tree': {'sha': self.tree}}, [pr], {'workflow_runs': [run]}, {'artifacts': artifacts}]
        return gh, run, artifacts

    def test_only_successful_associated_run_with_all_artifacts_is_reused(self):
        gh, _, _ = self.fixture()
        self.assertEqual({'run_id': 11, 'tree_sha': self.tree, 'base_sha': self.base},
                         find(gh, self.trigger, 'develop'))
        gh, _, artifacts = self.fixture()
        artifacts[-1]['expired'] = True
        self.assertIsNone(find(gh, self.trigger, 'develop'))
        gh, run, _ = self.fixture()
        run['pull_requests'][0]['number'] = 20
        self.assertIsNone(find(gh, self.trigger, 'develop'))

    def test_evidence_requires_exact_tree_and_version_only_preparation(self):
        gh, _, _ = self.fixture()
        gh.request.side_effect = None
        gh.request.return_value = {'tree': {'sha': self.tree}, 'parents': [{'sha': self.base}]}
        proof = {'tree_sha': self.tree, 'source_sha': self.source, 'version': '0.9.1-pr.96.1'}
        targets = {'expected_tree': self.tree, 'expected_source': self.prepared, 'trigger': self.trigger, 'base': self.base}
        with patch('scripts.ci.validation_evidence.subprocess.check_output', return_value='VERSION\0'):
            verify(gh, proof, **targets)
        with patch('scripts.ci.validation_evidence.subprocess.check_output', return_value='VERSION\0app/api.py\0'):
            with self.assertRaisesRegex(ValueError, 'além dos manifests'):
                verify(gh, proof, **targets)
        with self.assertRaisesRegex(ValueError, 'difere do merge'):
            verify(gh, proof | {'tree_sha': self.base}, **targets)
