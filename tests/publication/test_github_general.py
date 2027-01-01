"""Use the accepted GitHub controller without importing retired execution."""
import copy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.publication.controller import Request
from scripts.publication.github.general import CONTROLLER_EPOCH_BASE, Controller, current_epoch
from scripts.publication.github import admission
from scripts.publication.history import GITHUB_AUTHORITY_HEADS


class GitHubGeneralTests(unittest.TestCase):
    def test_selected_consumers_use_their_own_current_main_and_no_gitlab_source(self):
        for name in ('bijux-core', 'bijux-gnss', 'bijux.github.io', 'bijux-atlas', 'bijux-canon', 'bijux-masterclass',
                     'bijux-proteomics', 'bijux-phylogenetics', 'bijux-pollenomics'):
            with self.subTest(name=name):
                controller = Controller.__new__(Controller)
                controller.root = '/accepted'
                controller.initial = {'provider': 'github', 'commit_sha': 'c' * 40,
                                      'run_id': 1, 'attempt': 1, 'job_id': 2}
                states = []
                controller.journal = lambda value: states.append(copy.deepcopy(value))
                request = Request('dispatch', name, 'deploy-docs', 'a' * 40)
                anchor = GITHUB_AUTHORITY_HEADS[name]
                def public(root, path):
                    if '/compare/' in path:
                        return {'status': 'ahead', 'ahead_by': 1, 'merge_base_commit': {'sha': anchor}}
                    return {'sha': 'a' * 40}
                def execute(request, **values):
                    state = {'operation_identity': states[0]['operation_identity'],
                             'controller': controller.initial, 'remote_writes': False, 'status': 'admitted'}
                    values['retain'](state)
                    return state
                with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
                     patch.object(Request, 'validate'), \
                     patch('scripts.publication.github.general.documentation_destination',
                           return_value={'repository': name, 'path': '/' + name + '/'}), \
                     patch('scripts.publication.github.general.publication.default_public_reader', side_effect=public), \
                     patch('scripts.publication.github.general.publication.execute', side_effect=execute):
                    result = controller.execute(request, {})
                self.assertEqual(result['history_scope']['repository'], name)
                self.assertEqual(states[0]['operation_identity']['intent']['destination']['repository'], name)

    def test_consumer_route_rejects_foreign_destination_stale_main_and_releases(self):
        controller = Controller.__new__(Controller)
        controller.root = '/accepted'
        request = Request('preflight', 'bijux-core', 'deploy-docs', 'a' * 40)
        with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch.object(Request, 'validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux-gnss', 'path': '/'}):
            with self.assertRaisesRegex(ValueError, 'own accepted source'):
                controller.execute(request, {})
        with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch.object(Request, 'validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux-core', 'path': '/'}), \
             patch('scripts.publication.github.general.publication.default_public_reader',
                   return_value={'sha': 'b' * 40}):
            with self.assertRaisesRegex(ValueError, 'current GitHub main'):
                controller.execute(request, {})
        with self.assertRaisesRegex(ValueError, 'consumer documentation'):
            controller.execute(Request('dispatch', 'bijux-core', 'release-crates', 'a' * 40, 'v1.0.0'), {})

    def test_admission_checks_owner_and_github_source_before_any_publisher(self):
        env = {'PUBLICATION_TARGET_WORKFLOW': 'deploy-docs', 'PUBLICATION_TARGET_REPOSITORY': 'bijux-std',
               'PUBLICATION_TARGET_COMMIT': 'a' * 40, 'PUBLICATION_TARGET_RUN_ID': '7',
               'PUBLICATION_TARGET_RUN_ATTEMPT': '1', 'PUBLICATION_TARGET_PIPELINE_ID': '',
               'PUBLICATION_TARGET_TAG': '', 'PUBLICATION_TARGET_CANDIDATE_RUN': '',
               'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'bijux/bijux-iac',
               'GITHUB_REPOSITORY_ID': '1223469411', 'GITHUB_REPOSITORY_OWNER_ID': '222414480',
               'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_JOB': 'admission', 'GITHUB_ACTOR_ID': '222414480',
               'GITHUB_TRIGGERING_ACTOR': 'bijux', 'GITHUB_SHA': 'b' * 40, 'GH_TOKEN': 'represented-token'}
        api = Mock()
        with patch.dict('os.environ', env, clear=True), patch.object(admission, 'require_controller'), \
             patch.object(admission, 'validated_inventory', return_value={}), patch.object(Request, 'validate'), \
             patch.object(admission, 'clean_checkout'), \
             patch.object(admission, 'owning_modules', return_value=[SimpleNamespace(NativeAPI=lambda *args: api)]), \
             patch('scripts.publication.images.controller._main') as main:
            admission.main()
            main.assert_called_once()
            with patch.dict('os.environ', {'GITHUB_ACTOR_ID': '1'}), self.assertRaises(ValueError):
                admission.main()

    def test_source_proof_reuses_the_current_github_evidence_and_rechecks_it(self):
        controller = Controller.__new__(Controller)
        controller.root = Path('/accepted')
        controller.output = Path('/accepted/artifacts/publication/general-control')
        controller.environment = {'GH_TOKEN': 'represented-token'}
        controller.broker = SimpleNamespace(pins={'github': {'path': '/pinned-gh'}})
        controller.budget = object()
        controller.source_blobs = object()
        controller.modules = [None, None, None, None, SimpleNamespace(NativeAPI=object())]
        controller.controller_api = SimpleNamespace(closure=object(), actions=['checkout'])
        controller.capability = SimpleNamespace(trust=SimpleNamespace(
            ROOT_SHA256='a' * 64, materialize=lambda path: path))
        controller.source_modules = object()
        controller.parser = object()
        controller.proofs = {}
        proof = SimpleNamespace(fresh=lambda: {'status': 'admitted'})
        target = SimpleNamespace(metadata=lambda name: {})
        with patch('scripts.publication.github.general.claim_reads.Broker', return_value=object()), \
             patch('scripts.publication.github.general.claim_reads.Reader', return_value=target), \
             patch('scripts.publication.github.general.claim_reads.fresh_directory', side_effect=lambda path: path), \
             patch('scripts.publication.github.general.Sources', return_value=object()), \
             patch('scripts.publication.github.general.source.prepare', return_value=proof) as prepare:
            for _ in range(2):
                self.assertEqual(controller.admit_source('/accepted', 'bijux-std', 'b' * 40, None,
                                                         run_id=7, attempt=1), {'status': 'admitted'})
            prepare.assert_called_once()
            with self.assertRaisesRegex(ValueError, 'native foundation'):
                controller.admit_source('/accepted', 'bijux-std', 'b' * 40, 4, run_id=7, attempt=1)

    def test_controller_epoch_never_treats_old_or_foreign_sources_as_current(self):
        new, old, foreign = 'a' * 40, 'b' * 40, 'c' * 40
        def git(root, operation, flag, older, newer):
            if (older, newer) in {(CONTROLLER_EPOCH_BASE, new), (old, CONTROLLER_EPOCH_BASE)}:
                return ''
            raise ValueError('not an ancestor')
        with patch('scripts.publication.github.general.git', side_effect=git):
            self.assertFalse(current_epoch('/accepted', CONTROLLER_EPOCH_BASE))
            self.assertTrue(current_epoch('/accepted', new))
            self.assertFalse(current_epoch('/accepted', old))
            with self.assertRaises(ValueError):
                current_epoch('/accepted', foreign)

    def test_new_request_retains_identity_and_uses_native_adapters(self):
        controller = Controller.__new__(Controller)
        controller.root = '/accepted'
        controller.initial = {'provider': 'github', 'commit_sha': 'c' * 40,
                              'run_id': 1, 'attempt': 1, 'job_id': 2}
        states = []
        controller.journal = lambda value: states.append(copy.deepcopy(value))
        request = Request('dispatch', 'bijux-std', 'deploy-docs', 'a' * 40,
                          source_run_id=1, source_run_attempt=1)
        anchor = GITHUB_AUTHORITY_HEADS['bijux-std']
        def public(root, path):
            if '/compare/' in path:
                return {'status': 'ahead', 'ahead_by': 1, 'merge_base_commit': {'sha': anchor}}
            return {'sha': 'b' * 40}
        def execute(request, **values):
            self.assertEqual(values['source_admitter'].__self__, controller)
            self.assertEqual(values['history_reader'].__self__, controller)
            state = {'operation_identity': states[0]['operation_identity'], 'controller': controller.initial,
                     'remote_writes': False, 'status': 'admitted'}
            values['retain'](state)
            return state
        with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch.object(Request, 'validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux.github.io', 'path': '/std/'}), \
             patch('scripts.publication.github.general.publication.default_public_reader', side_effect=public), \
             patch('scripts.publication.github.general.publication.execute', side_effect=execute):
            result = controller.execute(request, {})
        self.assertEqual(len(states), 2)
        self.assertEqual(result['history_scope']['source_commit'], 'a' * 40)
        self.assertEqual(states[0]['operation_identity'], states[1]['operation_identity'])

    def test_nonfoundation_and_old_sources_refuse_before_dispatch(self):
        controller = Controller.__new__(Controller)
        controller.root = '/accepted'
        controller.initial = {'provider': 'github', 'commit_sha': 'c' * 40,
                              'run_id': 1, 'attempt': 1, 'job_id': 2}
        controller.journal = lambda value: None
        unsupported = Request('dispatch', 'bijux-unknown', 'deploy-docs', 'a' * 40)
        with self.assertRaisesRegex(ValueError, 'consumer documentation'):
            controller.execute(unsupported, {})
        anchor = GITHUB_AUTHORITY_HEADS['bijux-std']
        old = Request('dispatch', 'bijux-std', 'deploy-docs', anchor, source_run_id=1, source_run_attempt=1)
        with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch.object(Request, 'validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux.github.io', 'path': '/std/'}), \
             patch('scripts.publication.github.general.publication.default_public_reader', return_value={'sha': 'b' * 40}), \
             patch('scripts.publication.github.general.publication.execute') as execute:
            with self.assertRaisesRegex(ValueError, 'newer'):
                controller.execute(old, {})
        execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
