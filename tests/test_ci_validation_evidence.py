import unittest
from unittest.mock import patch

from scripts.ci.validation_evidence import find, verify


class ValidationEvidenceTests(unittest.TestCase):
    trigger, base, source, prepared, head, tree = (char * 40 for char in '12345a')

    def fixture(self):
        from unittest.mock import Mock

        gh = Mock(base='/repos/example/app')
        pr = {'number': 10, 'merged_at': '2026-01-01', 'merge_commit_sha': self.trigger,
              'head': {'sha': self.head, 'ref': 'feature', 'repo': {'id': 42}}, 'base': {'ref': 'develop'}}
        run = {'id': 11, 'run_number': 14, 'event': 'pull_request', 'path': '.github/workflows/ci.yml',
               'head_repository': {'id': 42}, 'head_branch': 'feature',
               'head_sha': self.head, 'conclusion': 'success', 'pull_requests': [{
            'number': 10, 'head': pr['head'], 'base': {'ref': 'develop', 'sha': self.base},
        }]}
        artifacts = [{'name': name, 'expired': False} for name in ('pr-validation', 'linux-report', 'browser-evidence')]
        commit = {'tree': {'sha': self.tree}, 'parents': [{'sha': self.base}, {'sha': self.head}]}
        gh.request.side_effect = [commit, [pr], {'workflow_runs': [run]}, {'artifacts': artifacts}]
        return gh, run, artifacts

    def test_only_successful_associated_run_with_all_artifacts_is_reused(self):
        gh, _, _ = self.fixture()
        self.assertEqual({'run_id': 11, 'tree_sha': self.tree, 'base_sha': self.base,
                          'head_sha': self.head, 'prerelease': 'pr.10.14'},
                         find(gh, self.trigger, 'develop'))
        gh, _, artifacts = self.fixture()
        artifacts[-1]['expired'] = True
        self.assertIsNone(find(gh, self.trigger, 'develop'))
        gh, run, _ = self.fixture()
        run['pull_requests'][0]['number'] = 20
        self.assertIsNone(find(gh, self.trigger, 'develop'))

    def test_merged_pr_with_empty_actions_associations(self):
        gh, run, _ = self.fixture()
        run['pull_requests'] = []
        match = find(gh, self.trigger, 'develop')
        self.assertEqual((self.base, self.head, 'pr.10.14'),
                         (match['base_sha'], match['head_sha'], match['prerelease']))
        for key, value in [('head_repository', {'id': 7}), ('head_branch', 'another'),
                           ('event', 'push'), ('path', 'other.yml'), ('conclusion', 'failure')]:
            with self.subTest(key=key):
                gh, run, _ = self.fixture()
                run.update(pull_requests=[], **{key: value})
                self.assertIsNone(find(gh, self.trigger, 'develop'))

    def test_evidence_requires_exact_tree_and_version_only_preparation(self):
        gh, _, _ = self.fixture()
        gh.request.side_effect = None
        gh.request.return_value = {'tree': {'sha': self.tree}, 'parents': [{'sha': self.base}, {'sha': self.head}]}
        proof = {'tree_sha': self.tree, 'source_sha': self.source, 'version': '0.9.1-pr.96.1'}
        targets = {'expected_tree': self.tree, 'expected_source': self.prepared, 'trigger': self.trigger,
                   'base': self.base, 'head': self.head, 'prerelease': 'pr.96.1'}
        with patch('scripts.ci.validation_evidence.subprocess.check_output', return_value='VERSION\0'):
            verify(gh, proof, **targets)
        with patch('scripts.ci.validation_evidence.subprocess.check_output', return_value='VERSION\0app/api.py\0'):
            with self.assertRaisesRegex(ValueError, 'além dos manifests'):
                verify(gh, proof, **targets)
        with self.assertRaisesRegex(ValueError, 'difere do merge'):
            verify(gh, proof | {'tree_sha': self.base}, **targets)
        for wrong in ('0.9.1-pr.96.2', '0.9.1-pr.90.1'):
            with self.assertRaisesRegex(ValueError, 'outra PR ou execução'):
                verify(gh, proof | {'version': wrong}, **targets)
        for wrong in ({'head': self.trigger}, {'base': self.source}):
            with self.assertRaisesRegex(ValueError, 'commit de validação'):
                verify(gh, proof, **(targets | wrong))
