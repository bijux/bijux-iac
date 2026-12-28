"""Represent complete provider-shaped custody; no live API qualification is claimed."""
import copy
import hashlib
import unittest

from scripts.governance.transition.gitlab import custody as transport


IDENTITIES = {
    88948041: ('bijux-oss/bijux-std', 350950093, 411531848, 382751821, None),
    88949531: ('bijux/bijux-std', 350953185, 411530836, 382788242, 22049447),
    88949971: ('bijux-oss/bijux-iac', 350954220, 411531855, 382756190, None),
    88950131: ('bijux/bijux-iac', 350954613, 411530852, 382788257, 22049448),
}


def access(identifier, level, key=None):
    return dict(id=identifier, access_level=level,
                access_level_description='Maintainers' if level else 'No one',
                user_id=None, group_id=None, member_role_id=None, deploy_key_id=key,
                retained_access_extension={'entries': ['preserve'], 'enabled': True})


class GitLabFreezeTests(unittest.TestCase):
    def setUp(self):
        self.select(88948041)

    def select(self, project):
        path, branch, push, merge, key = IDENTITIES[project]
        self.project = project
        prefix = 'projects/' + str(project)
        self.branch_endpoint = prefix + '/protected_branches/main'
        self.endpoint = prefix + '/deploy_keys/' + str(key) if key else self.branch_endpoint
        image = dict(id=branch, name='main', allow_force_push=False, inherited=False,
                     code_owner_approval_required=False, unprotect_access_levels=[],
                     push_access_levels=[access(push, 40 if key else 0, key)],
                     merge_access_levels=[access(merge, 0 if key else 40)],
                     retained_branch_extension={'conditions': ['unchanged']})
        self.objects = {prefix: dict(id=project, path_with_namespace=path, default_branch='main'),
                        self.branch_endpoint: image}
        if key:
            self.objects[self.endpoint] = dict(id=key, title='canonical mirror publication',
                can_push=True, created_at='2026-11-15T09:53:00Z', expires_at=None,
                key='ssh-ed25519 opaque-public-fixture', last_used_at=None,
                retained_key_extension={'conditions': ['unchanged']})
        self.before = self.read(self.endpoint)
        self.branch_before = self.read(self.branch_endpoint)
        self.writes, self.records, self.claimed = [], [], set()

    def read(self, endpoint):
        return copy.deepcopy(self.objects[endpoint])

    def write(self, method, endpoint, body):
        self.writes.append((method, endpoint, copy.deepcopy(body)))
        if method == 'PATCH':
            self.assertEqual(set(body), {'allowed_to_merge'})
            for incoming in body['allowed_to_merge']:
                rows = self.objects[endpoint]['merge_access_levels']
                row = next(row for row in rows if row['id'] == incoming['id'])
                row['access_level'] = incoming['access_level']
                row['access_level_description'] = 'Maintainers' if incoming['access_level'] else 'No one'
        else:
            self.assertEqual(method, 'PUT')
            self.assertEqual(set(body), {'can_push'})
            self.objects[endpoint]['can_push'] = body['can_push']

    def claim(self, proposal):
        if proposal['sha256'] in self.claimed:
            return False
        self.claimed.add(proposal['sha256'])
        return True

    def proposal(self, before=None, restore=None):
        return transport.plan(self.project, self.before if before is None else before,
            protected_branch=self.branch_before if self.endpoint != self.branch_endpoint else None,
            restore=restore)

    def execute(self, proposal=None, *, write=None, admit=None, claim=None, read=None):
        return transport.execute(self.proposal() if proposal is None else proposal,
            read=read or self.read, write=write or self.write,
            admit=admit or (lambda value: True), claim=claim or self.claim, retain=self.records.append)

    def test_four_surviving_identities_freeze_and_restore_every_unowned_field(self):
        for project in IDENTITIES:
            with self.subTest(project=project):
                self.select(project)
                original = copy.deepcopy(self.before)
                frozen = self.execute()
                restore = self.proposal(before=frozen, restore=original)
                actual = self.execute(restore)
                self.assertEqual(actual, original)
                self.assertEqual(self.read(self.branch_endpoint), self.branch_before)
                self.assertEqual([row['state'] for row in self.records],
                                 ['intent', 'observed', 'intent', 'observed'])
                self.assertEqual(self.before, original)
                self.assertNotEqual(restore['sha256'], self.proposal()['sha256'])

    def test_only_existing_merge_row_or_existing_key_permission_is_written(self):
        for project, (_, _, _, merge, key) in IDENTITIES.items():
            self.select(project)
            self.execute()
            expected = ('PUT', self.endpoint, {'can_push': False}) if key else (
                'PATCH', self.endpoint, {'allowed_to_merge': [{'id': merge, 'access_level': 0}]})
            self.assertEqual(self.writes, [expected])

    def test_additional_or_replaced_permissive_access_cannot_be_ignored(self):
        for project in IDENTITIES:
            for mutation in ['extra-merge', 'extra-push', 'wrong-row', 'hidden-user', 'force', 'inherited']:
                self.select(project)
                image = self.branch_before
                if mutation == 'extra-merge':
                    image['merge_access_levels'].append(access(123, 40))
                elif mutation == 'extra-push':
                    image['push_access_levels'].append(access(123, 40))
                elif mutation == 'wrong-row':
                    image['push_access_levels'][0]['id'] += 1
                elif mutation == 'hidden-user':
                    image['push_access_levels'][0]['user_id'] = 5
                elif mutation == 'force':
                    image['allow_force_push'] = True
                else:
                    image['inherited'] = True
                if self.endpoint == self.branch_endpoint:
                    self.before = copy.deepcopy(image)
                with self.subTest(project=project, mutation=mutation), self.assertRaises(ValueError):
                    self.proposal()
                self.assertEqual(self.writes, [])

    def test_missing_user_or_group_custody_is_not_interpreted_as_no_grant(self):
        for project in IDENTITIES:
            for field in ('user_id', 'group_id'):
                self.select(project)
                del self.branch_before['push_access_levels'][0][field]
                if self.endpoint == self.branch_endpoint:
                    self.before = copy.deepcopy(self.branch_before)
                with self.subTest(project=project, field=field), self.assertRaises(ValueError):
                    self.proposal()
                self.assertEqual(self.writes, [])

    def test_canonical_custom_role_identity_must_be_visible(self):
        for project in (88948041, 88949971):
            self.select(project)
            del self.before['merge_access_levels'][0]['member_role_id']
            with self.subTest(project=project), self.assertRaises(ValueError):
                self.proposal()

    def test_stale_complete_before_image_refuses_without_write(self):
        for project in IDENTITIES:
            self.select(project)
            proposal = self.proposal()
            self.objects[self.endpoint]['retained_new_field'] = 'changed'
            with self.assertRaisesRegex(ValueError, 'before-image'):
                self.execute(proposal)
            self.assertEqual(self.writes, [])
            self.assertEqual(self.records, [])

    def test_review_time_branch_drift_is_rechecked_before_claim_or_write(self):
        for project in IDENTITIES:
            self.select(project)
            def change(value):
                self.objects[self.branch_endpoint]['allow_force_push'] = True
                return True
            with self.assertRaises(ValueError):
                self.execute(admit=change)
            self.assertEqual(self.writes, [])
            self.assertEqual(self.claimed, set())

    def test_operator_and_claim_require_exact_true(self):
        for callback in ['admit', 'claim']:
            for answer in [False, None, 1, 'approved']:
                self.select(88948041)
                with self.subTest(callback=callback, answer=answer), self.assertRaises(ValueError):
                    self.execute(**{callback: lambda value: answer})
                self.assertEqual(self.writes, [])
                self.assertEqual(self.records, [])

    def test_complete_readback_loss_or_unknown_mutation_is_unknown(self):
        for project in IDENTITIES:
            self.select(project)
            def corrupt(method, endpoint, body):
                self.write(method, endpoint, body)
                self.objects[endpoint]['unowned_provider_field'] = 'changed'
            with self.assertRaisesRegex(ValueError, 'readback'):
                self.execute(write=corrupt)
            self.assertEqual(self.records[-1]['state'], 'unknown')
            self.assertFalse(self.records[-1]['retry_allowed'])

    def test_personal_key_operation_cannot_silently_change_retained_branch(self):
        self.select(88949531)
        def corrupt(method, endpoint, body):
            self.write(method, endpoint, body)
            self.objects[self.branch_endpoint]['push_access_levels'][0]['id'] += 1
        with self.assertRaisesRegex(ValueError, 'branch protection changed'):
            self.execute(write=corrupt)
        self.assertEqual(self.records[-1]['state'], 'unknown')

    def test_lost_applied_acknowledgement_retains_unknown_without_recovery_replay(self):
        def lost(method, endpoint, body):
            self.write(method, endpoint, body)
            raise TimeoutError('acknowledgement unavailable')
        proposal = self.proposal()
        with self.assertRaises(TimeoutError):
            self.execute(proposal, write=lost)
        self.assertEqual(self.records[-1],
                         {'state': 'unknown', 'sha256': proposal['sha256'], 'retry_allowed': False})
        with self.assertRaises(ValueError):
            self.execute(proposal)
        self.assertEqual(len(self.writes), 1)

    def test_unapplied_lost_acknowledgement_needs_the_durable_claim(self):
        attempts = []
        def lost(method, endpoint, body):
            attempts.append(endpoint)
            raise TimeoutError('request disposition unavailable')
        proposal = self.proposal()
        with self.assertRaises(TimeoutError):
            self.execute(proposal, write=lost)
        self.assertEqual(self.read(self.endpoint), self.before)
        with self.assertRaisesRegex(ValueError, 'Durable exclusive intent'):
            self.execute(proposal, write=lost)
        self.assertEqual(len(attempts), 1)
        self.assertEqual(self.records[-1]['state'], 'unknown')

    def test_restore_cannot_recreate_or_modify_an_unowned_identity(self):
        for project in IDENTITIES:
            for mutation in ['identity', 'unknown']:
                self.select(project)
                frozen = self.execute()
                restore = copy.deepcopy(self.before)
                if mutation == 'identity':
                    restore['id'] += 1
                else:
                    restore['unowned_field'] = 'changed'
                with self.subTest(project=project, mutation=mutation), self.assertRaises(ValueError):
                    self.proposal(before=frozen, restore=restore)
                self.assertEqual(len(self.writes), 1)

    def test_descriptor_route_and_project_tampering_refuse(self):
        proposal = self.proposal()
        proposal['body']['allowed_to_merge'][0]['id'] += 1
        proposal['sha256'] = hashlib.sha256(transport.canonical(
            {key: value for key, value in proposal.items() if key != 'sha256'})).hexdigest()
        with self.assertRaisesRegex(ValueError, 'narrow operation'):
            self.execute(proposal)
        for project in [True, 1, 88948042]:
            with self.assertRaises(ValueError):
                transport.plan(project, self.before)
        self.assertEqual(self.writes, [])

    def test_project_identity_is_qualified_before_and_after_request(self):
        for after in [False, True]:
            self.select(88948041)
            def read(endpoint):
                observed = self.read(endpoint)
                if endpoint == 'projects/88948041' and (not after or self.writes):
                    observed['path_with_namespace'] = 'unrelated/project'
                return observed
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, 'identity changed'):
                self.execute(read=read)
            self.assertEqual(len(self.writes), 1 if after else 0)
            self.assertEqual(self.records[-1]['state'], 'unknown') if after else None


if __name__ == '__main__':
    unittest.main(verbosity=2)
