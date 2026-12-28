"""Exercise broker boundaries with injected CLI responses; no provider mutations."""
import hashlib
import json
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.governance.transition import providers as transport
from scripts.inventory.repositories import ROOT


def envelope(value, headers=''):
    return ('HTTP/2.0 200 OK\r\n' + headers + '\r\n').encode() + json.dumps(value).encode()


class OperatorCliTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/transition-operator'
        parent.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix='operator-broker-', dir=parent)
        self.addCleanup(self.directory.cleanup)
        self.pins = {}
        for provider in transport.HOSTS:
            path = Path(self.directory.name) / provider
            path.write_bytes(provider.encode()); path.chmod(0o700)
            self.pins[provider] = {'path': str(path.resolve()), 'version': '1.2.3',
                                  'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        self.calls = []
        self.api_response = envelope({'accepted': True})

    def executor(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if argv[1:] == ['--version']:
            body = b'broker version 1.2.3\n'
        elif argv[1:3] == ['config', 'get']:
            body = {'api_host': b'', 'api_protocol': b'https', 'skip_tls_verify': b'false', 'http_unix_socket': b''}[argv[3]]
        elif argv[-1] == 'user':
            github = argv[0] == self.pins['github']['path']
            body = envelope({'id': 222414480 if github else 29627979,
                             'login' if github else 'username': 'bijux'})
        elif len(argv) > 1 and re.fullmatch(r'repos/bijux/[^/]+', argv[-1]):
            name = argv[-1][len('repos/'):]; body = envelope({'id': transport.TARGETS[name], 'full_name': name, 'default_branch': 'main'})
        elif len(argv) > 1 and re.fullmatch(r'projects/[0-9]+', argv[-1]):
            identifier = int(argv[-1].split('/')[1]); body = envelope({'id': identifier, 'path_with_namespace': transport.PROJECTS[identifier], 'default_branch': 'main'})
        else:
            body = self.api_response
        return subprocess.CompletedProcess(argv, 0, body, b'')

    def broker(self, **kwargs):
        return transport.Broker(self.pins, execute=self.executor, environment={}, **kwargs)

    def test_default_read_only_refuses_before_any_api_call(self):
        broker = self.broker()
        with self.assertRaisesRegex(ValueError, 'read-only'):
            broker.write('github', 'PUT', 'repos/bijux/bijux-std/actions/permissions', {'enabled': False})
        self.assertEqual(len(self.calls), 2)

    def test_fixed_origins_and_numeric_target_scope_exclude_secret_and_value_apis(self):
        broker = self.broker()
        for provider, path in [
            ('github', 'https://elsewhere/repos/bijux/bijux-std'),
            ('github', '/repos/bijux/bijux-std'), ('github', 'repos/bijux/other'),
            ('github', 'repos/bijux/bijux-std/../bijux-iac'),
            ('github', 'repos/bijux/bijux-std/actions/variables'),
            ('github', 'repos/bijux/bijux-std/actions/secrets'),
            ('gitlab', 'projects/88948041/variables'), ('gitlab', 'projects/1'),
            ('gitlab', 'projects/88948041/pipeline_schedules/1'),
            ('github', 'repos/bijux/bijux-std/rulesets?page=1&page=2'),
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                broker.read(provider, path)
        self.assertEqual(len(self.calls), 2)

    def test_rehearsal_branch_reads_are_closed_to_the_two_isolated_targets(self):
        suffixes = ['git/ref/heads/authority-rehearsal', 'rules/branches/authority-rehearsal']
        for repository in ['bijux/bijux-std-qualification', 'bijux/bijux-iac-qualification']:
            for suffix in suffixes:
                transport.endpoint('github', 'GET', 'repos/' + repository + '/' + suffix)
                with self.assertRaises(ValueError):
                    transport.endpoint('github', 'POST', 'repos/' + repository + '/' + suffix)
        for repository in ['bijux/bijux-std', 'bijux/bijux-iac']:
            for suffix in suffixes:
                with self.assertRaises(ValueError):
                    transport.endpoint('github', 'GET', 'repos/' + repository + '/' + suffix)
        for suffix in ['git/ref/heads/other', 'rules/branches/authority-rehearsal/other']:
            with self.assertRaises(ValueError):
                transport.endpoint('github', 'GET', 'repos/bijux/bijux-iac-qualification/' + suffix)

    def test_actions_policy_transport_uses_qualified_api_and_excludes_arbitrary_updates(self):
        broker = self.broker()
        broker.read('github', 'repos/bijux/bijux-iac/actions/policies?includes_parents=true')
        self.assertIn('X-GitHub-Api-Version: 2026-03-10', self.calls[-1][0])
        for method, suffix in [('PUT', 'actions/policies/1'), ('POST', 'actions/policies/1'),
                               ('DELETE', 'actions/policies')]:
            with self.subTest(method=method), self.assertRaises(ValueError):
                transport.endpoint('github', method, 'repos/bijux/bijux-iac/' + suffix)

    def test_every_mutation_entrypoint_binds_actor_and_structured_stdin(self):
        broker = self.broker(write_enabled=True)
        body = {'rules': [{'type': 'update'}], 'bypass_actors': []}
        broker.request('github', 'PUT', 'repos/bijux/bijux-std/rulesets/15229269', body)
        calls = [(argv, kwargs) for argv, kwargs in self.calls if len(argv) > 1 and argv[1] == 'api']
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][0][-1], 'user')
        self.assertIn('github.com', calls[2][0])
        self.assertEqual(calls[2][0][-2:], ['--input', '-'])
        self.assertEqual(json.loads(calls[2][1]['input']), body)
        self.assertNotIn('shell', calls[2][1])

    def test_wrong_actor_blocks_mutation(self):
        broker = self.broker(write_enabled=True)
        original = broker.execute
        def changed(argv, **kwargs):
            if argv[-1] == 'user':
                return subprocess.CompletedProcess(argv, 0, envelope({'id': 1, 'login': 'other'}), b'')
            return original(argv, **kwargs)
        broker.execute = changed
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            broker.write('github', 'PUT', 'repos/bijux/bijux-std/actions/permissions', {'enabled': True})
        self.assertFalse(any('--method' in argv and argv[argv.index('--method') + 1] != 'GET'
                             for argv, _ in self.calls))

    def test_external_decision_is_checked_after_all_broker_identity_reads(self):
        broker=self.broker(write_enabled=True)
        def expired():
            api=[argv for argv,_ in self.calls if len(argv)>1 and argv[1]=='api']
            self.assertEqual(len(api),2)
            self.assertEqual(api[0][-1],'user')
            return False
        broker.mutation_guard=expired
        with self.assertRaisesRegex(ValueError,'Final operator decision'):
            broker.write('github','PUT','repos/bijux/bijux-std/actions/permissions',{'enabled':False})
        self.assertFalse(any('--method' in argv and argv[argv.index('--method')+1]!='GET'
                             for argv,_ in self.calls))

    def test_credential_debug_and_host_overrides_refuse_before_broker_execution(self):
        for key in transport.OVERRIDES:
            with self.subTest(key=key), self.assertRaises(ValueError):
                transport.Broker(self.pins, execute=self.executor, environment={key: 'private-marker'})
        self.assertEqual(self.calls, [])

    def test_binary_replacement_refuses_and_pins_are_copied(self):
        broker = self.broker()
        original = self.pins['github']['path']
        self.pins['github']['path'] = 'changed'
        self.assertEqual(broker.pins['github']['path'], original)
        Path(original).write_bytes(b'different')
        with self.assertRaisesRegex(ValueError, 'bytes changed'):
            broker.read('github', 'user')
        self.assertEqual(len(self.calls), 2)

    def test_unknown_mutation_fields_and_rights_expansion_refuse(self):
        broker = self.broker(write_enabled=True)
        for path, body in [
            ('repos/bijux/bijux-std/actions/permissions', {'enabled': True, 'allowed_actions': 'all'}),
            ('repos/bijux/bijux-std/actions/permissions/workflow', {'default_workflow_permissions': 'write'}),
            ('repos/bijux/bijux-std/rulesets/1', {'visibility': 'public'}),
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                broker.write('github', 'PUT', path, body)
        self.assertEqual(len(self.calls), 2)

    def test_denied_mutation_retains_only_status_and_never_retries(self):
        broker = self.broker(write_enabled=True)
        original = broker.execute; writes = []
        def denied(argv, **kwargs):
            if '--method' in argv and argv[argv.index('--method') + 1] != 'GET':
                writes.append(argv)
                return subprocess.CompletedProcess(argv, 1, b'private-response', b'private-marker (HTTP 403)')
            return original(argv, **kwargs)
        broker.execute = denied
        with self.assertRaises(transport.TransportError) as result:
            broker.write('gitlab', 'PUT', 'projects/88949531/deploy_keys/22049447', {'can_push': False})
        self.assertTrue(result.exception.unknown)
        self.assertEqual(result.exception.status, 403)
        self.assertNotIn('private-marker', str(result.exception))
        self.assertEqual(len(writes), 1)

    def test_mutation_timeout_is_unknown_without_automatic_retry(self):
        broker = self.broker(write_enabled=True); original = broker.execute; writes = []
        def timeout(argv, **kwargs):
            if '--method' in argv and argv[argv.index('--method') + 1] != 'GET':
                writes.append(argv)
                raise subprocess.TimeoutExpired(argv, 30, stderr=b'private-marker')
            return original(argv, **kwargs)
        broker.execute = timeout
        with self.assertRaises(transport.TransportError) as result:
            broker.write('github', 'PUT', 'repos/bijux/bijux-iac/actions/workflows/123/disable', {})
        self.assertTrue(result.exception.unknown)
        self.assertEqual(len(writes), 1)
        self.assertNotIn('private-marker', str(result.exception))

    def test_complete_pagination_metadata_excludes_unrelated_headers(self):
        broker = self.broker()
        self.api_response = envelope([{'id': 1}], 'X-Total: 3\r\nX-Total-Pages: 2\r\nX-Page: 1\r\n'
                                     'X-Per-Page: 2\r\nX-Next-Page: 2\r\nSet-Cookie: private-marker\r\n')
        value = broker.read_response('gitlab', 'projects/88948041/protected_branches?per_page=2&page=1')
        self.assertEqual(value['pagination'], {'x-total': 3, 'x-total-pages': 2,
                         'x-page': 1, 'x-per-page': 2, 'x-next-page': 2})
        self.assertNotIn('private-marker', json.dumps(value))
        self.api_response = envelope({'total_count': 2},
            'Link: <https://api.github.com/repos/bijux/bijux-std/rulesets?page=2>; rel="next"\r\n')
        self.assertEqual(broker.read_response('github', 'repos/bijux/bijux-std/rulesets')['pagination']
                         ['link'][0]['relation'], 'next')

    def test_ambiguous_or_off_origin_pagination_refuses(self):
        broker = self.broker()
        for headers in ['Link: <https://elsewhere/path>; rel="next"\r\n',
                        'Link: <https://api.github.com/path>; rel="next"\r\nLink: duplicate\r\n']:
            self.api_response = envelope({}, headers)
            with self.subTest(headers=headers), self.assertRaises(transport.TransportError):
                broker.read('github', 'repos/bijux/bijux-std/rulesets')

    def test_wrong_repository_identity_blocks_before_mutation(self):
        broker = self.broker(write_enabled=True)
        original = broker.execute
        def changed(argv, **kwargs):
            if argv[-1] == 'repos/bijux/bijux-std':
                return subprocess.CompletedProcess(argv, 0, envelope({'id': 1,
                    'full_name': 'bijux/bijux-std', 'default_branch': 'main'}), b'')
            return original(argv, **kwargs)
        broker.execute = changed
        with self.assertRaisesRegex(ValueError, 'target identity changed'):
            broker.write('github', 'PUT', 'repos/bijux/bijux-std/actions/permissions', {'enabled': False})
        self.assertFalse(any('--method' in argv and argv[argv.index('--method') + 1] != 'GET'
                             for argv, _ in self.calls))

    def test_safe_config_getters_refuse_hidden_origin_or_tls_override(self):
        broker = self.broker()
        original = broker.execute
        def changed(argv, **kwargs):
            if argv[1:4] == ['config', 'get', 'api_host']:
                return subprocess.CompletedProcess(argv, 0, b'elsewhere', b'')
            return original(argv, **kwargs)
        broker.execute = changed
        with self.assertRaisesRegex(ValueError, 'API origin'):
            broker.read('github', 'user')
        self.assertFalse(any(len(argv) > 1 and argv[1] == 'api' for argv, _ in self.calls))

    def test_pagination_cannot_retain_credentials_or_change_collection_filters(self):
        broker = self.broker()
        for link in [
            'https://api.github.com/repos/bijux/bijux-std/rulesets?access_token=synthetic-private-marker&page=2',
            'https://api.github.com/repos/bijux/bijux-iac/rulesets?page=2',
            'https://api.github.com/repos/bijux/bijux-std/actions/workflows?page=2',
            'https://api.github.com/repos/bijux/bijux-std/rulesets?page=2&per_page=50',
            'https://api.github.com/repos/bijux/bijux-std/rulesets?page=2&includes_parents=false',
        ]:
            self.api_response = envelope({}, 'Link: <' + link + '>; rel="next"\r\n')
            with self.subTest(link=link), self.assertRaises(transport.TransportError) as result:
                broker.read('github', 'repos/bijux/bijux-std/rulesets')
            self.assertNotIn('synthetic-private-marker', str(result.exception))
        self.api_response = envelope({}, 'Link: <https://api.github.com/repositories/1212849789/rulesets?page=2>; rel="next"\r\n')
        value = broker.read_response('github', 'repos/bijux/bijux-std/rulesets')
        self.assertEqual(value['pagination'], {'link': [{'relation': 'next', 'page': 2, 'per_page': 30}]})
        self.assertNotIn('https://', json.dumps(value['pagination']))

    def test_publication_control_uses_environment_body_not_project_settings(self):
        broker = self.broker(write_enabled=True)
        path = 'projects/88949971/protected_environments/publication-control'
        with self.assertRaisesRegex(ValueError, 'deployment grants'):
            broker.write('gitlab', 'PUT', path, {'jobs_enabled': False})
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(broker.write('gitlab', 'PUT', path,
                         {'deploy_access_levels': [{'id': 37445811, '_destroy': True}]}), {'accepted': True})
        self.assertEqual(json.loads(self.calls[-1][1]['input']),
                         {'deploy_access_levels': [{'id': 37445811, '_destroy': True}]})

    def test_duplicate_or_oversized_json_is_unavailable(self):
        broker = self.broker()
        for output in [b'HTTP/2.0 200 OK\r\n\r\n{"id":1,"id":2}',
                       b'HTTP/2.0 200 OK\r\n\r\n{"id":NaN}']:
            self.api_response = output
            with self.assertRaises(transport.TransportError):
                broker.read('github', 'repos/bijux/bijux-std/rulesets')
        self.api_response = b'HTTP/2.0 200 OK\r\n\r\n' + b' ' * 100
        with patch('scripts.governance.transition.providers.MAX_JSON', 64), self.assertRaises(transport.TransportError):
            broker.read('github', 'repos/bijux/bijux-std/rulesets')


if __name__ == '__main__':
    unittest.main(verbosity=2)
