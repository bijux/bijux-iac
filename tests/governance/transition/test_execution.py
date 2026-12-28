"""Exercise repository exclusion and persisted unknown outcome with real files."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from scripts.governance.transition.github import admission as admission_transport
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.execution import execute, repository_lock
from scripts.inventory.repositories import ROOT
from tests.governance.transition import test_admission as fixtures
from tests.governance.transition import test_gitlab_custody as gitlab_fixtures
from tests.governance.transition import test_runtime_execution as runtime_fixtures


class SerializedTransitionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AdmissionTransportTests()
        self.fixture.setUp()
        parent = ROOT / 'artifacts/transition-execution'
        parent.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix='serialized-', dir=parent)
        self.addCleanup(self.directory.cleanup)
        self.store = IntentStore(self.directory.name)
        self.addCleanup(self.store.close)

    def apply(self, proposal=None, put=None, admit=lambda proposal: True):
        def read(provider, path):
            self.assertEqual(provider, 'github'); return self.fixture.read(path)
        def write(provider, method, path, body):
            self.assertEqual((provider, method), ('github', 'PUT'))
            return (put or self.fixture.put)(path, body)
        return execute(self.store, proposal or self.fixture.proposal(), read=read, write=write, admit=admit)

    def test_outer_repository_lock_covers_even_different_descriptor(self):
        proposal = self.fixture.proposal()
        with repository_lock(self.store, proposal['repository']):
            with self.assertRaisesRegex(ValueError, 'Another operator'):
                self.apply()
        self.assertEqual(self.fixture.writes, [])

    def test_unknown_without_application_blocks_different_digest_after_restart(self):
        def lost(endpoint, body):
            raise TimeoutError('unavailable')
        with self.assertRaises(TimeoutError):
            self.apply(put=lost)
        before = copy.deepcopy(self.fixture.before)
        before['name'] = 'different-approved-descriptor'
        changed = admission_transport.plan(self.fixture.repo, self.fixture.identifier,
                                           before, self.fixture.history)
        self.assertNotEqual(changed['sha256'], self.fixture.proposal()['sha256'])
        self.store.close()
        self.store = IntentStore(self.directory.name)
        self.addCleanup(self.store.close)
        with self.assertRaisesRegex(ValueError, 'unresolved disposition'):
            self.apply(changed)
        self.assertEqual(self.fixture.writes, [])

    def test_verified_success_allows_distinct_recovery_and_preserves_claims(self):
        before = copy.deepcopy(self.fixture.before)
        frozen = self.apply()
        restore = admission_transport.plan(self.fixture.repo, self.fixture.identifier, frozen,
                                           self.fixture.history, restore=before)
        actual = self.apply(restore)
        self.assertTrue(admission_transport.equivalent(actual, before))
        self.assertEqual(len(list(Path(self.directory.name).glob('*.intent.json'))), 2)
        self.assertEqual(list(Path(self.directory.name).glob('*.unresolved.json')), [])

    def test_interrupted_write_keeps_unknown_observation_and_repository_hold(self):
        def interrupted(endpoint, body):
            self.fixture.put(endpoint, body)
            raise KeyboardInterrupt('request interrupted')
        with self.assertRaises(KeyboardInterrupt):
            self.apply(put=interrupted)
        records=[json.loads(path.read_bytes()) for path in
                 Path(self.directory.name).glob('*.observation.json')]
        self.assertTrue(any(row.get('state')=='unknown' for row in records))
        with self.assertRaisesRegex(ValueError, 'unresolved disposition'):
            self.apply()
        self.assertEqual(len(self.fixture.writes), 1)

    def test_gitlab_custody_uses_the_same_repository_store(self):
        fixture = gitlab_fixtures.GitLabFreezeTests(); fixture.setUp()
        def read(provider, path):
            self.assertEqual(provider, 'gitlab'); return fixture.read(path)
        def write(provider, method, path, body):
            self.assertEqual(provider, 'gitlab'); return fixture.write(method, path, body)
        frozen = execute(self.store, fixture.proposal(), read=read, write=write, admit=lambda value: True)
        self.assertEqual(frozen['merge_access_levels'][0]['access_level'], 0)
        self.assertEqual(len(list(Path(self.directory.name).glob('*.intent.json'))), 1)
        self.assertEqual(list(Path(self.directory.name).glob('*.unresolved.json')), [])

    def test_unknown_github_operation_blocks_gitlab_for_the_same_repository(self):
        fixture = gitlab_fixtures.GitLabFreezeTests(); fixture.setUp()
        def lost(endpoint, body):
            raise TimeoutError('unknown request')
        with self.assertRaises(TimeoutError):
            self.apply(put=lost)
        def forbidden(*args):
            self.fail('Cross-provider hold must refuse before provider requests')
        with self.assertRaisesRegex(ValueError, 'unresolved disposition'):
            execute(self.store, fixture.proposal(), read=forbidden, write=forbidden,
                    admit=lambda value: True)
        self.assertEqual(fixture.writes, [])

    def test_missing_admission_creates_no_durable_claim(self):
        with self.assertRaises(ValueError):
            self.apply(admit=lambda proposal: False)
        self.assertEqual(list(Path(self.directory.name).glob('*.intent.json')), [])
        self.assertEqual(list(Path(self.directory.name).glob('*.unresolved.json')), [])

    def test_runtime_fence_uses_repository_exclusion_and_retains_grants(self):
        fixture=runtime_fixtures.RuntimeExecutionTests();fixture.setUp()
        def read(provider,path):
            self.assertEqual(provider,'gitlab');return fixture.current
        def write(provider,method,path,body):
            self.assertEqual(provider,'gitlab');return fixture.write(method,path,body)
        result=execute(self.store,fixture.proposal(),read=read,write=write,
                       admit=lambda value:True,observe_runtime=fixture.observe)
        self.assertEqual(result['builds_access_level'],'disabled')
        self.assertEqual(list(Path(self.directory.name).glob('*.unresolved.json')),[])
        self.assertEqual(len(fixture.environments),2)

    def test_missing_complete_runtime_observer_refuses_without_intent(self):
        fixture=runtime_fixtures.RuntimeExecutionTests();fixture.setUp()
        with self.assertRaises(ValueError):
            execute(self.store,fixture.proposal(),read=lambda *args:fixture.current,
                    write=lambda *args:self.fail('No runtime observer must refuse'),
                    admit=lambda value:True)
        self.assertEqual(list(Path(self.directory.name).glob('*.intent.json')),[])


if __name__ == '__main__':
    unittest.main(verbosity=2)
