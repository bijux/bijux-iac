"""Recover current image-controller custody without inventing legacy receipts."""
from __future__ import annotations

import copy
import hashlib
import io
import re
import zipfile

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.images.claims import CONTROLLER, positive
from scripts.publication.requests import require_identity


def image_root(body, parser):
    """Classify immutable owning source, never a candidate's claimed operation."""
    document = parser(body)
    require(isinstance(document, dict), 'Historical controller source is unavailable')
    value = document.get('env', {}).get('PUBLICATION_FOUNDATION_IMAGE_REQUEST')
    if value is None:
        require(b'release-foundation-image' not in body,
                'An unrecognized foundation publisher cannot be excluded from current custody')
        return False
    require(value == '${{ inputs.foundation_image_request }}',
            'Historical image controller uses an unrecognized request binding')
    return True


def receipt_archive(body, *, run, attempt, caller, artifacts, reserve):
    """Keep original intents while refusing a final state that erases uncertainty."""
    filename = 'github-' + str(run['id']) + '-' + str(attempt) + '.json'
    require(isinstance(body, bytes) and 0 < len(body) <= 32 * 1024 * 1024,
            'Current controller receipt archive exceeds its bounded transport')
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        members = [row.filename for row in archive.infolist() if not row.is_dir()]
    require(2 <= len(members) <= 33 and len(set(members)) == len(members)
            and filename in members and all(name == filename or re.fullmatch(
                r'receipt-history/[a-f0-9]{64}\.json', name) for name in members),
            'Current controller custody omits its final receipt or introduces unknown members')
    files = artifacts.archive_members(body, allowed_members=set(members), reserve=reserve)['files']
    final = strict_json(files[filename]); states = []
    for name, raw in files.items():
        if name == filename: continue
        require(hashlib.sha256(raw).hexdigest() == name.split('/')[1][:-5],
                'Retained original controller state differs from its content identity')
        states.append(strict_json(raw))
    require(files[filename] in [files[name] for name in files if name != filename],
            'Current controller final receipt is absent from its durable original history')
    require_identity(final.get('operation_identity'))
    for state in states:
        owner = state.get('controller', {})
        require(state.get('operation_identity') == final['operation_identity']
                and state.get('foundation_image_request') == final.get('foundation_image_request')
                and owner.get('provider') == 'github' and owner.get('commit_sha') == run['head_sha']
                and owner.get('run_id') == run['id'] and owner.get('attempt') == attempt
                and owner.get('job_id') == caller['id'],
                'Original controller state borrows another request or native execution')
    uncertain = any(state.get('remote_write_attempted') is True or state.get('remote_writes') is None for state in states)
    require(not uncertain or final.get('remote_write_attempted') is True
            and (final.get('remote_writes') is None or final.get('remote_writes') is True),
            'Current controller final receipt erases its original possible write')
    acknowledgments = [state.get('dispatch') for state in states if state.get('remote_writes') is True]
    require(not acknowledgments or all(value == final.get('dispatch') for value in acknowledgments)
            and final.get('remote_writes') is True,
            'Current controller final receipt erases or changes an acknowledged publisher')
    return final


# This accepted source ran the pinned verifier before entering its only publisher.
# Other revisions must establish their own proof before omitting receipt custody.
VERIFIER_CANCELLATION_SOURCE = '4575b295cb120024ec68c94c77922513bc63ffea'


def cancelled_before_operation(frame, caller):
    """Recognize a provider-observed stop before the accepted publisher step."""
    if frame.get('head_sha') != VERIFIER_CANCELLATION_SOURCE:
        return False
    repository = frame.get('repository', {})
    actors = (frame.get('actor', {}), frame.get('triggering_actor', {}))
    if not (frame.get('status') == 'completed' and frame.get('conclusion') == 'cancelled'
            and repository.get('id') == CONTROLLER['repository_id']
            and repository.get('full_name') == CONTROLLER['repository']
            and repository.get('owner', {}).get('id') == CONTROLLER['owner_id']
            and all(actor.get('id') == CONTROLLER['owner_id'] and actor.get('login') == 'bijux'
                    for actor in actors)
            and caller.get('conclusion') == 'cancelled'):
        return False
    steps = caller.get('steps')
    if not isinstance(steps, list) or not all(isinstance(step, dict) for step in steps):
        return False
    expected = {
        2: ('Checkout accepted controller source and history', 'success'),
        3: ('Require maintained proof verifier', 'cancelled'),
        4: ('Execute the selected operation through the exclusive controller', 'skipped'),
        5: ('Attest exact retained foundation publication claim', 'skipped'),
        6: ('Retain maintained foundation claim bundle', 'skipped'),
        7: ('Retain exact public foundation claim members', 'skipped'),
    }
    by_number = {step.get('number'): step for step in steps}
    if len(by_number) != len(steps):
        return False
    return all(number in by_number and by_number[number].get('name') == name
               and by_number[number].get('status') == 'completed'
               and by_number[number].get('conclusion') == conclusion
               for number, (name, conclusion) in expected.items())


# Recorded operator invocation, not an independent review or admission result.
# https://github.com/bijux/bijux-iac/actions/runs/52564076972
OBSERVED_CORE_PREFLIGHT = {
    'run_id': 52564076972, 'attempt': 1, 'job_id': 162638783328,
    'source': VERIFIER_CANCELLATION_SOURCE, 'operation': 'preflight',
    'repository': 'bijux-core', 'workflow': 'deploy-docs',
    'commit': 'ba2b6adc1376dbb821050f00560f468835e17094',
    'artifact_id': 18161934739,
    'member': 'blocked-a7bedd2bc69944269646ecd3d0c9a9f2.json',
    'sha256': '3f536738a74e0d6676bef42b85acc72f01ebfc65665b16145dc4c3223950d1a2',
}


def recorded_preflight(frame, caller, meta, body, *, artifacts, reserve):
    """Bind one observed read-only invocation to its exact provider custody."""
    record = OBSERVED_CORE_PREFLIGHT
    if not (frame.get('id') == record['run_id'] and frame.get('run_attempt') == record['attempt']
            and frame.get('head_sha') == record['source'] and frame.get('status') == 'completed'
            and frame.get('conclusion') == 'failure' and caller.get('id') == record['job_id']
            and caller.get('status') == 'completed' and caller.get('conclusion') == 'failure'
            and meta.get('id') == record['artifact_id'] and meta.get('expired') is False):
        return False
    repository = frame.get('repository', {})
    actors = (frame.get('actor', {}), frame.get('triggering_actor', {}))
    if not (repository.get('id') == CONTROLLER['repository_id']
            and repository.get('full_name') == CONTROLLER['repository']
            and repository.get('owner', {}).get('id') == CONTROLLER['owner_id']
            and all(actor.get('id') == CONTROLLER['owner_id'] and actor.get('login') == 'bijux'
                    for actor in actors)):
        return False
    steps = caller.get('steps')
    if not isinstance(steps, list) or not all(isinstance(step, dict) for step in steps):
        return False
    expected = {
        2: ('Checkout accepted controller source and history', 'success'),
        3: ('Require maintained proof verifier', 'success'),
        4: ('Execute the selected operation through the exclusive controller', 'failure'),
        5: ('Attest exact retained foundation publication claim', 'skipped'),
        6: ('Retain maintained foundation claim bundle', 'skipped'),
        7: ('Retain exact public foundation claim members', 'skipped'),
        8: ('Retain physical controller receipt without credentials', 'success'),
    }
    by_number = {step.get('number'): step for step in steps}
    if len(by_number) != len(steps) or not all(
            number in by_number and by_number[number].get('name') == name
            and by_number[number].get('status') == 'completed'
            and by_number[number].get('conclusion') == conclusion
            for number, (name, conclusion) in expected.items()):
        return False
    if not isinstance(body, bytes) or not 0 < len(body) <= 32 * 1024 * 1024:
        return False
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = [row.filename for row in archive.infolist() if not row.is_dir()]
    if names != [record['member']]:
        return False
    files = artifacts.archive_members(body, allowed_members=set(names), reserve=reserve)['files']
    raw = files[record['member']]
    return (hashlib.sha256(raw).hexdigest() == record['sha256']
            and strict_json(raw) == {'version': 1, 'authority': 'manual-publication-request',
                                     'status': 'blocked', 'error_type': 'ValueError'})


class History:
    """Cache immutable artifact bytes; recapture the complete run census each call."""
    def __init__(self, *, api, controller, source_bytes, parser, artifacts, source_filter=None):
        self.api, self.controller = api, copy.deepcopy(controller)
        self.source_bytes, self.parser, self.artifacts = source_bytes, parser, artifacts
        self.source_filter = source_filter
        self.cache = {}; self.sources = {}; self.legacy = []

    def __call__(self):
        api = self.api; controller = self.controller
        route = '/actions/workflows/' + str(controller['workflow_id']) + '/runs'
        before = api.pages(route, 'workflow_runs')['workflow_runs']
        require(isinstance(before, list) and len(before) <= 1000
                and all(isinstance(row, dict) and positive(row.get('id')) for row in before)
                and len({row['id'] for row in before}) == len(before),
                'Complete current controller run population is unavailable')
        executions = []; legacy = []
        for run in before:
            if run.get('event') != 'workflow_dispatch' or run.get('head_branch') != 'main': continue
            sha = run.get('head_sha')
            require(isinstance(sha, str) and re.fullmatch('[a-f0-9]{40}', sha)
                    and positive(run.get('run_attempt')) and run['run_attempt'] <= 10,
                    'Controller source or attempt catalogue is unavailable')
            if self.source_filter is not None and not self.source_filter(sha):
                legacy.append({'run_id': run['id'], 'source_revision': sha,
                               'receipt_observation': 'outside current controller epoch'})
                continue
            if sha not in self.sources:
                self.sources[sha] = image_root(self.source_bytes(CONTROLLER['repository'], sha,
                    CONTROLLER['workflow']), self.parser)
            if not self.sources[sha]:
                legacy.append({'run_id': run['id'], 'source_revision': sha,
                    'receipt_observation': 'unavailable; retained legacy accounting'})
                continue
            for attempt in range(1, run['run_attempt'] + 1):
                if run['id'] == controller['run_id'] and attempt == controller['attempt']: continue
                frame = api.request('/actions/runs/' + str(run['id']) + '/attempts/' + str(attempt))
                jobs = api.pages('/actions/runs/' + str(run['id']) + '/attempts/' + str(attempt) + '/jobs', 'jobs')['jobs']
                callers = [row for row in jobs if row.get('name') == 'publication / control']
                require(frame.get('id') == run['id'] and frame.get('run_attempt') == attempt
                        and frame.get('head_sha') == sha and frame.get('path') == CONTROLLER['workflow']
                        and frame.get('event') == 'workflow_dispatch' and frame.get('head_branch') == 'main'
                        and len(callers) == 1, 'Current controller historical physical owner differs')
                caller = callers[0]
                require(caller.get('run_id') == run['id'] and caller.get('run_attempt') == attempt
                        and caller.get('head_sha') == sha and caller.get('status') == 'completed',
                        'Current earlier controller is active or its native ownership differs')
                if cancelled_before_operation(frame, caller):
                    legacy.append({'run_id': run['id'], 'source_revision': sha,
                                   'receipt_observation': 'provider-confirmed stop before publisher execution'})
                    continue
                if caller.get('started_at') is None:
                    require(caller.get('conclusion') == 'skipped',
                            'An unstarted controller cannot imply that a possible write was absent')
                    continue
                name = 'publication-control-' + str(run['id']) + '-' + str(attempt)
                rows = api.pages('/actions/runs/' + str(run['id']) + '/artifacts', 'artifacts')['artifacts']
                selected = [row for row in rows if row.get('name') == name]
                require(len(selected) == 1, 'Current controller original custody is missing or ambiguous')
                meta = selected[0]; key = (run['id'], attempt)
                if key not in self.cache:
                    _, body = api.artifact(meta['id'], run={**run, 'run_attempt': attempt}, name=name, observed_metadata=meta)
                    if recorded_preflight(frame, caller, meta, body, artifacts=self.artifacts,
                                          reserve=api.reserve_expansion):
                        self.cache[key] = (copy.deepcopy(meta), None)
                    else:
                        receipt = receipt_archive(body, run=run, attempt=attempt, caller=caller,
                            artifacts=self.artifacts, reserve=api.reserve_expansion)
                        self.cache[key] = (copy.deepcopy(meta), receipt)
                require(meta == self.cache[key][0], 'Retained current controller artifact changed')
                if self.cache[key][1] is None:
                    legacy.append({'run_id': run['id'], 'source_revision': sha,
                                   'receipt_observation': 'recorded preflight; admission not established'})
                    continue
                executions.append({'execution': 'github:' + str(run['id']) + ':' + str(attempt),
                                   'receipt': copy.deepcopy(self.cache[key][1])})
        require(api.pages(route, 'workflow_runs')['workflow_runs'] == before,
                'Complete current controller population changed during history capture')
        self.legacy = legacy
        return {'complete': True, 'executions': executions}

    def observation(self):
        return {'scope': 'source-owned-image-controller', 'legacy_controller_runs': copy.deepcopy(self.legacy),
                'legacy_history': 'unavailable', 'legacy_execution_outcomes': 'not-inferred'}
