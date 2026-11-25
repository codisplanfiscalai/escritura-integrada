import json
from pathlib import Path
import tempfile
import unittest

from scripts.ci.checks import collect, inventory, partition, test_ids


class ParallelChecksTests(unittest.TestCase):
    def test_partition_keeps_module_fixtures_and_all_cases(self):
        modules = [unittest.TestSuite(unittest.FunctionTestCase(lambda: None) for _ in range(size))
                   for size in (2, 8, 1, 6, 4, 5)]
        suite = unittest.TestSuite(modules)
        groups = partition(suite, 3)
        for group in groups:
            self.assertEqual(sorted(group, key=modules.index), list(group))
        assignments = [id(module) for group in groups for module in group]
        self.assertCountEqual(assignments, [id(module) for module in modules])
        self.assertCountEqual([case for group in groups for case in test_ids(group)], list(test_ids(suite)))
        self.assertEqual(inventory(groups), inventory(partition(suite, 3)))

    def test_collect_requires_matching_successful_reports_with_complete_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            destination = directory / 'linux-checks.json'
            metadata = {'version': '1.2.3', 'source_sha': 'a' * 40}
            assignment = [{'count': 2, 'sha256': 'b' * 64}, {'count': 3, 'sha256': 'c' * 64}]
            paths = [directory / f'shard-{index}.json' for index in range(2)]
            for index, path in enumerate(paths):
                report = dict(metadata, schema_version=1, platform='linux', shard=index, ok=True, errors=0,
                              failures=0, skipped=1, tests_run=assignment[index]['count'], shards=assignment,
                              duration_seconds=index + 1, started_at=f'2026-01-01T00:0{index}:00Z',
                              frontend_assets=['index.js'])
                if index == 0:
                    report['frontend_tests'] = {'ok': True}
                path.write_text(json.dumps(report), encoding='utf-8')
                path.with_suffix('.log').write_text(f'Testes do grupo {index}\n', encoding='utf-8')
            collect(directory, destination, count=2, **metadata)
            result = json.loads(destination.read_text())
            self.assertEqual((5, 2, 2), (result['tests_run'], result['skipped'], result['duration_seconds']))
            self.assertIn('Testes do grupo 1', destination.with_suffix('.log').read_text())

            original = json.loads(paths[1].read_text())
            for change in ({'ok': False}, {'source_sha': 'd' * 40}, {'tests_run': 2}, {'shard': 0},
                           {'shards': [assignment[1], assignment[1]]}):
                with self.subTest(change=change):
                    paths[1].write_text(json.dumps(original | change), encoding='utf-8')
                    with self.assertRaises(ValueError):
                        collect(directory, destination, count=2, **metadata)
            paths[1].unlink()
            with self.assertRaises(FileNotFoundError):
                collect(directory, destination, count=2, **metadata)
