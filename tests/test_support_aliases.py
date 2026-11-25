import json
import unittest
from unittest.mock import Mock, patch

from scripts.ci import support_aliases
from scripts.image_tools import SERVICE_IMAGE_NAMES, image_plan


class SupportAliasesTests(unittest.TestCase):
    def setUp(self):
        self.plan = {'branch': 'develop', 'channel': 'develop', 'version': '0.9.1-dev.12', 'source_sha': '1' * 40}
        self.manifest = image_plan(self.plan['version'], 'develop', self.plan['source_sha'])
        self.manifest.update(status='published', smoke={'status': 'passed'})
        for item in self.manifest['images'].values():
            item.update(digest='sha256:' + '2' * 64, image_id='sha256:' + '3' * 64)
        self.registry = {name: Mock() for name in SERVICE_IMAGE_NAMES}
        self.source = {'digest': 'sha256:' + '2' * 64, 'raw': json.dumps({'config': {'digest': 'sha256:' + '3' * 64}})}
        for registry in self.registry.values():
            registry.manifest.side_effect = [self.source, None, self.source]

    def promote(self):
        with (patch.object(support_aliases, 'validate_plan'), patch.object(support_aliases, 'guard'),
              patch.object(support_aliases, 'head', return_value=self.plan['source_sha'])):
            return support_aliases.promote(Mock(), self.plan, self.manifest, 'test-fixture', 'test-actor', self.registry.__getitem__)

    def test_promotes_only_published_support_images_and_skips_unchanged_aliases(self):
        self.registry['postgres'].manifest.side_effect = [self.source, self.source]
        report = self.promote()
        self.assertEqual(set(report['images']), set(SERVICE_IMAGE_NAMES))
        self.assertFalse(report['images']['postgres']['changed'])
        self.registry['postgres'].put_alias.assert_not_called()
        for name in set(SERVICE_IMAGE_NAMES) - {'postgres'}:
            self.registry[name].put_alias.assert_called_once_with('latest', self.source)

    def test_candidate_mismatch_is_rejected_before_any_alias_write(self):
        self.registry[SERVICE_IMAGE_NAMES[-1]].manifest.side_effect = [{**self.source, 'digest': 'sha256:' + '4' * 64}]
        with self.assertRaisesRegex(RuntimeError, 'diverge'):
            self.promote()
        for registry in self.registry.values():
            registry.put_alias.assert_not_called()
