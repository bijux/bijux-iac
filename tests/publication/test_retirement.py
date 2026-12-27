"""Old CI, hidden writer grants and pending work never qualify a new controller."""
import io
import json
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch

from scripts.publication.retirement import observe_retirement


class RetirementReadbackTests(unittest.TestCase):
    def observe(self, failure=None):
        paths = {88948041: 'bijux-oss/bijux-std', 88949971: 'bijux-oss/bijux-iac',
                 88949531: 'bijux/bijux-std', 88950131: 'bijux/bijux-iac'}
        calls = []
        class Response(io.BytesIO):
            status = 200
            def geturl(self):return self.url
        class Opener:
            def open(self, request, timeout):
                calls.append(request);path = urlsplit(request.full_url).path;identifier = int(path.split('/')[4])
                if '/protected_branches/' in path:
                    grant = {'access_level': 0, 'user_id': None, 'group_id': None, 'deploy_key_id': None}
                    if failure == 'hidden-grant':grant.pop('deploy_key_id')
                    value = {'name': 'main', 'allow_force_push': False,
                        'push_access_levels': [grant], 'merge_access_levels': [grant]}
                elif path.endswith('/pipelines'):
                    value = [{'id': 1}] if failure == 'queued' else []
                else:
                    value = {'id': identifier, 'path_with_namespace': paths[identifier], 'default_branch': 'main',
                        'builds_access_level': 'disabled', 'jobs_enabled': False, 'shared_runners_enabled': False,
                        'group_runners_enabled': False, 'auto_devops_enabled': False}
                    if failure == 'ci-enabled':value['jobs_enabled'] = True
                    if failure == 'unavailable':value.pop('builds_access_level')
                response = Response(json.dumps(value).encode());response.url = request.full_url
                response.headers = {'X-Page': '1', 'X-Per-Page': '100', 'X-Next-Page': ''}
                return response
        with patch('scripts.publication.retirement.build_opener', return_value=Opener()):
            result = observe_retirement()
        self.assertTrue(all(call.get_method() == 'GET' and call.full_url.startswith('https://gitlab.com/api/v4/projects/') for call in calls))
        return result

    def test_complete_disabled_roles_and_empty_parent_child_queues_qualify_readback_only(self):
        result = self.observe()
        self.assertEqual(result['status'], 'observed-nonexecuting')
        self.assertEqual(result['requests'], 56)

    def test_enabled_missing_opaque_and_queued_old_routes_refuse(self):
        for failure in ('ci-enabled', 'unavailable', 'hidden-grant', 'queued'):
            with self.subTest(failure=failure), self.assertRaises(ValueError):
                self.observe(failure)
