"""A changed candidate cannot evade package/version claims or uncertain custody."""
import copy
import json
from types import SimpleNamespace
import unittest

from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.publication.controller import Request
from scripts.publication import requests
from scripts.publication.images import history
from scripts.publication.images.request import ImageRequest
from tests.publication.test_image_request import identity_api


def represented_contract():
    """Control the typed owner boundary; do not replace its real schema tests."""
    def profile(repository, *args):
        name = repository.split('/')[1]
        return {'profile': 'standards' if name == 'bijux-std' else 'governance-read-only',
                'destination': 'ghcr.io/bijux/' + name}
    def inputs(value, repository, **kwargs):
        subject = {'schema_version': 1, **profile(repository), 'repository': repository,
                   'repository_id': GITHUB_IDENTITIES[repository.split('/')[1]], 'owner_id': 222414480,
                   'operation': value['operation'], 'source_revision': value['accepted_commit'],
                   'release_tag': value['release_tag'], 'version': value['release_tag'][1:]}
        if value['operation'] in {'bootstrap', 'promote', 'repair-mapping'}:
            subject.update(candidate_run=int(value['candidate_run']), candidate_attempt=int(value['candidate_attempt']),
                image_digest=value['image_digest'], platform_manifests=json.loads(value['platform_manifests_json']),
                candidate_evidence_sha256=value['candidate_evidence_sha256'])
        if value['operation'] == 'repair-mapping': subject['signer_revision'] = kwargs.get('signer_revision')
        return subject
    return identity_api(SimpleNamespace(WORKFLOW='release-foundation-image', profile=profile, inputs=inputs))


class ImageHistoryTests(unittest.TestCase):
    def setUp(self):
        self.contract = represented_contract()
        self.payload = dict(operation='promote', accepted_commit='a' * 40, release_tag='v0.1.0',
            candidate_run='7', candidate_attempt='2', image_digest='sha256:' + 'b' * 64,
            platform_manifests_json=json.dumps({'linux/amd64': 'sha256:' + 'c' * 64,
                                               'linux/arm64': 'sha256:' + 'd' * 64}),
            candidate_evidence_sha256='e' * 64)

    def bind(self, *, repository='bijux-std', **changes):
        return ImageRequest.bind(repository, {**self.payload, **changes}, contract=self.contract)

    def row(self, image=None, *, outcome='acknowledged', execution='github:1:1', operation='dispatch'):
        image = self.bind() if image is None else image
        subject = image.subject(contract=self.contract)
        request = Request(operation, image.repository, self.contract.WORKFLOW,
                          subject['source_revision'], subject['release_tag'],
                          str(subject.get('candidate_run', '')))
        destination = dict(repository=image.repository, commit=subject['source_revision'], path=None)
        receipt = {'operation_identity': requests.operation_identity(request, destination),
                   'foundation_image_request': image.identity(contract=self.contract)}
        if outcome == 'acknowledged':
            receipt.update(status='dispatched', remote_write_attempted=True, remote_writes=True,
                           dispatch={'workflow_run_id': 41})
        elif outcome == 'unknown':
            receipt.update(status='dispatch-failed', failed_stage='dispatch',
                           remote_write_attempted=True, remote_writes=None)
        else:
            receipt.update(status='blocked', failed_stage='publisher-admission',
                           remote_write_attempted=False, remote_writes=False)
        return {'execution': execution, 'receipt': receipt}

    def reduce(self, *rows, image=None):
        return history.reconcile(image or self.bind(), {'complete': True, 'executions': list(rows)},
                                 contract=self.contract)

    def test_empty_history_and_confirmed_pre_request_stops_do_not_reserve_a_version(self):
        self.assertTrue(self.reduce()['dispatch_allowed'])
        previous = self.bind(image_digest='sha256:' + 'f' * 64)
        row = self.row(previous, outcome='blocked', operation='preflight')
        self.assertTrue(self.reduce(row)['dispatch_allowed'])

    def test_same_acknowledged_request_deduplicates_exactly_one_downstream_run(self):
        first = self.row(); second = self.row(execution='github:2:1')
        result = self.reduce(first, second)
        self.assertEqual(result['status'], 'already-dispatched')
        self.assertFalse(result['dispatch_allowed'])
        self.assertEqual(result['acknowledged_run_ids'], [41])
        second['receipt']['dispatch']['workflow_run_id'] = 42
        with self.assertRaisesRegex(ValueError, 'Multiple downstream'):
            self.reduce(first, second)

    def test_same_version_changed_digest_attempt_source_or_evidence_cannot_replay(self):
        for change in ({'image_digest': 'sha256:' + 'f' * 64}, {'candidate_attempt': '3'},
                       {'accepted_commit': 'f' * 40}, {'candidate_evidence_sha256': 'f' * 64},
                       {'platform_manifests_json': json.dumps({'linux/amd64': 'sha256:' + 'f' * 64,
                                                              'linux/arm64': 'sha256:' + 'd' * 64})}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'already claims'):
                self.reduce(self.row(self.bind(**change)))

    def test_unknown_package_outcome_blocks_even_a_later_version_without_replaying(self):
        for tag in ('v0.1.0', 'v0.0.1'):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'independent readback'):
                self.reduce(self.row(self.bind(release_tag=tag), outcome='unknown'))

    def test_other_foundation_does_not_require_an_image_or_recovery_for_std_only_release(self):
        row = self.row(self.bind(repository='bijux-iac'), outcome='unknown')
        self.assertTrue(self.reduce(row)['dispatch_allowed'])

    def test_candidate_acknowledgement_is_not_a_stable_promotion_claim(self):
        payload = {name: '' if name not in ('operation', 'accepted_commit', 'release_tag') else value
                   for name, value in self.payload.items()}
        payload['operation'] = 'candidate'
        candidate = ImageRequest.bind('bijux-std', payload, contract=self.contract)
        self.assertTrue(self.reduce(self.row(candidate))['dispatch_allowed'])
        with self.assertRaisesRegex(ValueError, 'Only promotion'):
            self.reduce(image=candidate)

    def test_forged_missing_or_wrongly_bound_image_identity_refuses(self):
        for change in ('missing', 'digest', 'subject', 'source', 'tag', 'candidate', 'destination'):
            row = self.row(); receipt = row['receipt']
            if change == 'missing':
                receipt.pop('foundation_image_request')
            elif change == 'digest':
                receipt['foundation_image_request']['sha256'] = '0' * 64
            elif change == 'subject':
                receipt['foundation_image_request']['request']['subject']['image_digest'] = 'sha256:' + '0' * 64
            else:
                intent = receipt['operation_identity']['intent']
                if change == 'source': intent['source_commit'] = '0' * 40
                elif change == 'tag': intent['release_tag'] = 'v0.0.1'
                elif change == 'candidate': intent['candidate_run'] = '8'
                else: intent['destination']['repository'] = 'bijux.github.io'
                import hashlib
                receipt['operation_identity']['sha256'] = hashlib.sha256(
                    json.dumps(intent, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.reduce(row)

    def test_contradictory_read_only_or_false_write_outcomes_refuse(self):
        with self.assertRaisesRegex(ValueError, 'Read-only'):
            self.reduce(self.row(operation='preflight'))
        row = self.row(); row['receipt'].update(remote_write_attempted=False, remote_writes=False)
        with self.assertRaises(ValueError): self.reduce(row)

    def test_incomplete_duplicate_or_unrelated_receipts_cannot_supply_image_history(self):
        row = self.row()
        with self.assertRaises(ValueError): self.reduce(row, copy.deepcopy(row))
        with self.assertRaises(ValueError):
            history.reconcile(self.bind(), {'complete': False, 'executions': []}, contract=self.contract)
        request = Request('dispatch', 'bijux-std', 'release-ghcr', 'a' * 40, 'v0.1.0')
        row['receipt']['operation_identity'] = requests.operation_identity(request,
            dict(repository='bijux-std', commit='a' * 40, path=None))
        with self.assertRaisesRegex(ValueError, 'unrelated'):
            self.reduce(row)

    def test_retained_oras_unknown_or_same_version_claim_cannot_be_relabelled_as_an_image(self):
        for outcome, tag in [('acknowledged', 'v0.1.0'), ('unknown', 'v0.0.1')]:
            row = self.row(outcome=outcome); row['receipt'].pop('foundation_image_request')
            old = Request('dispatch', 'bijux-std', 'release-ghcr', 'a' * 40, tag)
            row['receipt']['operation_identity'] = requests.operation_identity(old,
                dict(repository='bijux-std', commit='a' * 40, path=None))
            with self.subTest(outcome=outcome), self.assertRaisesRegex(ValueError, 'GHCR'):
                self.reduce(row)

    def test_retained_oras_confirmed_no_write_does_not_reserve_an_image_version(self):
        row = self.row(outcome='blocked'); row['receipt'].pop('foundation_image_request')
        old = Request('preflight', 'bijux-std', 'release-ghcr', 'a' * 40, 'v0.1.0')
        row['receipt']['operation_identity'] = requests.operation_identity(old,
            dict(repository='bijux-std', commit='a' * 40, path=None))
        self.assertTrue(self.reduce(row)['dispatch_allowed'])


if __name__ == '__main__':
    unittest.main()
