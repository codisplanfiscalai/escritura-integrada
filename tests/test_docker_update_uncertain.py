"""A new plan must not duplicate a download whose outcome is unknown."""
import json
from pathlib import Path
import tempfile
import unittest

import test_docker_updates as base


class UncertainPullTests(unittest.TestCase):
    def test_pull_timeout_blocks_new_plan_even_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / 'executor.sqlite3'
            fake = base.FakeDocker()
            fake.failure = 'timeout'
            executor = base.Executor(ledger, fake)
            try:
                plan = executor.check()
                job = executor.prepare(plan['id'], '1'*32, '1')
            finally:
                executor.close()
            fake.failure = None
            executor = base.Executor(ledger, fake)
            try:
                self.assertEqual(job['id'],executor.prepare(plan['id'],'1'*32,'1')['id'])
                fresh = executor.check()
                with self.assertRaises(base.Refusal) as error:
                    executor.prepare(fresh['id'],'2'*32,'1')
                self.assertEqual('pull_outcome_unknown', error.exception.code)
                self.assertEqual(1,fake.pulls)
                self.assertFalse(executor.status()['jobs'][0]['application_updated'])
                self.assertTrue(executor.status()['jobs'][0]['pull_outcome_uncertain'])
                # A different parent index can still address the same platform image.
                fake.target['digest'] = base.digest('8')
                fresh = executor.check()
                with self.assertRaises(base.Refusal):
                    executor.prepare(fresh['id'],'3'*32,'1')
                # A different platform target is not a duplicate.
                fake.target['platform_digest'] = base.digest('8')
                fresh = executor.check()
                executor.prepare(fresh['id'],'4'*32,'1')
            finally:
                executor.close()
            self.assertEqual(2,fake.pulls)
            self.assertEqual('prepared',executor.status()['jobs'][0]['state'])

    def test_restart_preserves_phase_and_only_blocks_uncertain_pull(self):
        for state in ('queued','pulling','validating'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                fake = base.FakeDocker()
                ledger = Path(tmp) / 'executor.sqlite3'
                executor = base.Executor(ledger,fake)
                plan = executor.check()
                with executor.db() as db:
                    db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)',
                               ('9'*32,'1'*32,plan['id'],'1',1,1,state,json.dumps(plan),None))
                executor.close()
                recovered = base.Executor(ledger,fake)
                try:
                    old = recovered.status()['jobs'][0]
                    self.assertEqual('interrupted',old['state'])
                    fresh = recovered.check()
                    if state in ('pulling','validating'):
                        self.assertTrue(old['pull_outcome_uncertain'])
                        with self.assertRaises(base.Refusal) as error:
                            recovered.prepare(fresh['id'],'2'*32,'1')
                        self.assertEqual('pull_outcome_unknown',error.exception.code)
                    else:
                        recovered.prepare(fresh['id'],'2'*32,'1')
                finally:
                    recovered.close()
                self.assertEqual(int(state=='queued'),fake.pulls)

    def test_timeout_before_pull_does_not_block_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = base.FakeDocker()
            executor = base.Executor(Path(tmp) / 'executor.sqlite3',fake)
            try:
                first = executor.check()
                with base.patch.object(fake,'space',side_effect=base.Refusal('Timeout de leitura.', 'docker_timeout')):
                    executor.prepare(first['id'],'1'*32,'1')
                    executor.close()
                self.assertEqual(0,fake.pulls)
                self.assertFalse(executor.status()['jobs'][0].get('pull_outcome_uncertain',False))
                self.assertEqual('failed',executor.status()['jobs'][0]['state'])
            finally:
                executor.close()
            retry = base.Executor(executor.ledger,fake)
            try:
                fresh = retry.check()
                retry.prepare(fresh['id'],'2'*32,'1')
            finally:
                retry.close()
            self.assertEqual(1,fake.pulls)
            self.assertEqual('prepared',retry.status()['jobs'][0]['state'])
