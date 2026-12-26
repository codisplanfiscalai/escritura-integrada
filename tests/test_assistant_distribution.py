"""Regressions for the Core image dependency of native/offline distribution."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import assistant_distribution as distribution
import export_images
from image_tools import IMAGE_NAMES
from smoke_storage import legacy_sqlite_layout


class AssistantDistributionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'deploy').mkdir()
        self.lock = {
            'protocol': '1.0', 'sdk': '0.7.0', 'version': '0.7.0',
            'revision': 'a' * 40,
            'image': 'ghcr.io/wkarts/argws-assistant-core@sha256:' + 'b' * 64,
        }
        self.write_lock()
        self.image = {
            'Id': 'sha256:' + 'c' * 64,
            'RepoDigests': [self.lock['image']],
            'Config': {'Labels': {'org.opencontainers.image.revision': self.lock['revision']}},
            'Os': 'linux', 'Architecture': 'amd64',
        }

    def write_lock(self):
        (self.root / 'deploy/assistant-image.lock.json').write_text(json.dumps(self.lock))

    def inspected(self, image=None):
        return subprocess.CompletedProcess([], 0, json.dumps([image or self.image]), '')

    def test_clean_daemon_downloads_only_the_locked_digest_before_acceptance(self):
        responses = [subprocess.CompletedProcess([], 1, '', 'image absent'),
                     subprocess.CompletedProcess([], 0, '', ''), self.inspected()]
        with mock.patch.object(distribution.subprocess, 'run', side_effect=responses) as run:
            result = distribution.prepare_image(self.root)
        self.assertEqual(result['image_id'], self.image['Id'])
        self.assertEqual([c.args[0] for c in run.call_args_list],
                         [['docker', 'image', 'inspect', self.lock['image']],
                          ['docker', 'pull', self.lock['image']],
                          ['docker', 'image', 'inspect', self.lock['image']]])

    def test_preloaded_verified_image_needs_no_registry_read(self):
        with mock.patch.object(distribution.subprocess, 'run', return_value=self.inspected()) as run:
            distribution.prepare_image(self.root)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][:3], ['docker', 'image', 'inspect'])

    def test_wrong_digest_revision_or_platform_is_rejected_without_download(self):
        bad_images = []
        for key, value in [('RepoDigests', []), ('Architecture', 'arm64'), ('Id', 'not-an-id')]:
            image = copy.deepcopy(self.image)
            image[key] = value
            bad_images.append(image)
        image = copy.deepcopy(self.image)
        image['Config']['Labels']['org.opencontainers.image.revision'] = 'd' * 40
        bad_images.append(image)
        for image in bad_images:
            with self.subTest(image=image), mock.patch.object(
                    distribution.subprocess, 'run', return_value=self.inspected(image)) as run:
                with self.assertRaisesRegex(RuntimeError, 'diverge'):
                    distribution.prepare_image(self.root)
                self.assertEqual(run.call_count, 1)

    def test_failed_pull_blocks_acceptance_without_exposing_registry_response(self):
        responses = [subprocess.CompletedProcess([], 1, '', ''),
                     subprocess.CompletedProcess([], 1, '', 'private-token-do-not-log')]
        with mock.patch.object(distribution.subprocess, 'run', side_effect=responses) as run:
            with self.assertRaises(RuntimeError) as caught:
                distribution.prepare_image(self.root)
        self.assertNotIn('private-token-do-not-log', str(caught.exception))
        self.assertEqual(run.call_count, 2)

    def test_untrusted_repository_is_refused_before_docker(self):
        self.lock['image'] = 'example.invalid/other@sha256:' + 'b' * 64
        self.write_lock()
        with mock.patch.object(distribution.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                distribution.prepare_image(self.root)
        run.assert_not_called()

    def test_sdk_version_is_validated_without_pinning_an_obsolete_release(self):
        self.lock['sdk'] = '0.7.1'
        self.write_lock()
        self.assertEqual(distribution.lock(self.root)['sdk'], '0.7.1')
        for invalid in ('', 'latest', '0.7', '0.7.1-unknown'):
            self.lock['sdk'] = invalid
            self.write_lock()
            with self.assertRaises(ValueError):
                distribution.lock(self.root)

    def test_offline_reference_matches_the_exported_version(self):
        self.assertEqual(distribution.offline_reference(self.root),
                         'ghcr.io/wkarts/argws-assistant-core:0.7.0')

    def test_legacy_fixture_has_no_new_service_or_undefined_transport_volume(self):
        current = json.loads((ROOT / 'deploy/develop/compose.yaml').read_text())
        legacy = legacy_sqlite_layout(copy.deepcopy(current))
        self.assertIn('assistant-core', current['services'])
        self.assertNotIn('assistant-core', legacy['services'])
        self.assertNotIn('assistant', legacy['services']['app']['networks'])
        for service in legacy['services'].values():
            for mount in service.get('volumes', []):
                if isinstance(mount, dict) and mount.get('type') == 'volume':
                    self.assertIn(mount['source'], legacy['volumes'])
                self.assertFalse(isinstance(mount, dict) and mount.get('target') == '/run/assistant')

    def verify_archive(self, mismatch=False):
        manifest = {'images': {
            name: {'reference': 'fixture-' + name + ':1',
                   'image_id': 'sha256:' + format(index + 1, '064x')}
            for index, name in enumerate(IMAGE_NAMES)}}
        assistant = {'reference': 'ghcr.io/wkarts/argws-assistant-core:0.7.0',
                     'image_id': 'sha256:' + 'f' * 64}
        ids = {item['reference']: item['image_id'] for item in manifest['images'].values()}
        ids[assistant['reference']] = ('sha256:' + 'e' * 64) if mismatch else assistant['image_id']
        commands = []

        def run(command, **kwargs):
            commands.append(command)
            if command[:3] == ['docker', 'image', 'inspect']:
                return subprocess.CompletedProcess(command, 1, '', 'absent before load')
            return subprocess.CompletedProcess(command, 0, '', '')

        with mock.patch.object(export_images, 'run', side_effect=run), \
                mock.patch.object(export_images, 'image_id', side_effect=ids.__getitem__), \
                mock.patch.object(export_images, 'read_json', return_value={'status': 'passed'}):
            if mismatch:
                with self.assertRaisesRegex(RuntimeError, 'Core recarregado diverge'):
                    export_images.verify_load(manifest, Path('fixture.tar.gz'), Path('fixture.json'), assistant)
            else:
                result = export_images.verify_load(manifest, Path('fixture.tar.gz'), Path('fixture.json'), assistant)
                self.assertEqual(result['status'], 'passed')
        self.assertFalse(any(c[:2] == ['docker', 'pull'] for c in commands))
        return commands

    def test_verified_archive_uses_offline_smoke_without_registry(self):
        commands = self.verify_archive()
        smoke = next(c for c in commands if len(c) > 1 and c[1] == 'scripts/smoke_images.py')
        self.assertIn('--offline', smoke)

    def test_wrong_core_image_after_load_stops_before_compose(self):
        commands = self.verify_archive(mismatch=True)
        self.assertFalse(any(len(c) > 1 and c[1] == 'scripts/smoke_images.py' for c in commands))


if __name__ == '__main__':
    unittest.main()
