"""Recover current image-controller custody without inventing legacy receipts."""
from __future__ import annotations

import copy
import hashlib
import io
import json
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


def receipt_archive(body, *, run, attempt, caller, artifacts, reserve, preparation_allowed=lambda: False):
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
    prepared = [state for state in states if 'preparation' in state]
    if prepared:
        require(preparation_allowed(), 'Preparation source contract is unavailable')
        original_preparation = prepared[0].get('preparation')
        for state in prepared:
            prep = state.get('preparation')
            require(isinstance(prep, dict) and set(prep) == {'version', 'invocation', 'sha256'}
                    and prep == original_preparation and prep.get('version') == 1
                    and isinstance(prep.get('invocation'), dict)
                    and set(prep['invocation']) == {'PUBLICATION_OPERATION', 'PUBLICATION_TARGET_REPOSITORY',
                        'PUBLICATION_TARGET_WORKFLOW', 'PUBLICATION_TARGET_COMMIT', 'PUBLICATION_TARGET_TAG',
                        'PUBLICATION_TARGET_CANDIDATE_RUN', 'PUBLICATION_TARGET_PIPELINE_ID',
                        'PUBLICATION_TARGET_RUN_ID', 'PUBLICATION_TARGET_RUN_ATTEMPT'}
                    and all(isinstance(value, str) and len(value) <= 256
                            for value in prep['invocation'].values())
                    and prep.get('sha256') == hashlib.sha256(json.dumps(prep['invocation'], sort_keys=True,
                        separators=(',', ':')).encode()).hexdigest()
                    and state.get('remote_writes') is False and state.get('remote_write_attempted') is False
                    and state.get('failed_stage') == 'request-preparation'
                    and state.get('status') in {'operation-not-completed', 'blocked'},
                    'Preparation custody is malformed or suggests a write')
    identity = final.get('operation_identity')
    preparation_refusal = (identity is None and bool(prepared) and final.get('status') == 'blocked'
                           and final.get('failed_stage') == 'request-preparation')
    if not preparation_refusal:
        require_identity(identity)
        if prepared:
            invocation = prepared[0]['preparation']['invocation']; intent = identity['intent']
            require((invocation['PUBLICATION_OPERATION'] or 'preflight') == intent['operation']
                    and invocation['PUBLICATION_TARGET_REPOSITORY'] == intent['source_repository']
                    and invocation['PUBLICATION_TARGET_WORKFLOW'] == intent['workflow']
                    and invocation['PUBLICATION_TARGET_COMMIT'] == intent['source_commit']
                    and invocation['PUBLICATION_TARGET_TAG'] == intent['release_tag']
                    and invocation['PUBLICATION_TARGET_CANDIDATE_RUN'] == intent['candidate_run'],
                    'Preparation invocation differs from its completed operation identity')
    for state in states:
        owner = state.get('controller', {})
        require((state.get('operation_identity') == identity or state in prepared
                 and state.get('operation_identity') is None)
                and state.get('foundation_image_request') == final.get('foundation_image_request')
                and owner.get('provider') == 'github' and owner.get('commit_sha') == run['head_sha']
                and owner.get('run_id') == run['id'] and owner.get('attempt') == attempt
                and owner.get('job_id') == caller['id'],
                'Original controller state borrows another request or native execution')
    if preparation_refusal:
        require(all(state in prepared and state.get('operation_identity') is None for state in states),
                'Preparation refusal cannot erase a retained operation')
        return {'preparation_refusal': True}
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


PREPARATION_SOURCE_HASHES = {'.github/workflows/publication-control.yml': '5a4a5086d24f95eabd0696d444fff6f763b56d349e72f03135bb8268e197640c',
 'scripts/execution/receipts.py': 'c82f7a32af81b6f53a3a3ce16818f8b6eedec7878d76ee5c40f713f4a5097be0',
 'scripts/publication/__main__.py': 'daf67dc92b7a0f58ce6f9c7816604a61f74a5e7bf118a748aa61853f6b4afe0c',
 'scripts/publication/authority.py': '31457b62f719b5015c5689757944ad90d39f9db5c02078fc294fedf6bfae68da',
 'scripts/publication/controller.py': 'b5caaa24073d6aa08819e925cbf64cf73878697e86ac09df8304684b171047a8',
 'scripts/publication/credentials.py': 'ed2d444a46aebf2274d55aa10bdd58977c64d546a3ac0e56b0b8f8d12dd43c44',
 'scripts/publication/github/claim_reads.py': '7ab8c424f44fff8eafa49d3c90747580a26a3927e44b4828ee2e25073bce46ed',
 'scripts/publication/github/credentials.py': '530e3eca93485729400f07b68af6ad54465e20034f92188c0aa5244af829b2f3',
 'scripts/publication/github/general.py': '2c39a9cbf883e54322972811498655b53c468b805da42d1c1373d0efcc1958a3',
 'scripts/publication/images/application.py': '8933b5586aa2f7e4e53a99cfb66c05b4f9c983e2c17dc2741e20b2f628b0d815',
 'scripts/publication/images/controller.py': '17c814c3ac992f96d8cc054c66aa4d242a28b41901e73910ee574a637a03d1fc',
 'scripts/publication/images/lifecycle.py': 'e7f8d9a4a169aa8cd9b2d0e15f86c61c6f1c9567e5a77001f72dffd25cf62554'}


PREPARATION_DIAGNOSTICS_SOURCE_HASHES = {'.github/workflows/publication-control.yml': '5a4a5086d24f95eabd0696d444fff6f763b56d349e72f03135bb8268e197640c',
 'scripts/execution/receipts.py': 'c82f7a32af81b6f53a3a3ce16818f8b6eedec7878d76ee5c40f713f4a5097be0',
 'scripts/publication/__main__.py': '17ef6dee83211ee41ec2bce2d9407744cd947a9d58ab2676a90b8028beff9605',
 'scripts/publication/authority.py': '31457b62f719b5015c5689757944ad90d39f9db5c02078fc294fedf6bfae68da',
 'scripts/publication/controller.py': '2c81da7520bb0456cf546af98958a45ccf45a128477cae4958151bfe7f5405e8',
 'scripts/publication/credentials.py': 'ed2d444a46aebf2274d55aa10bdd58977c64d546a3ac0e56b0b8f8d12dd43c44',
 'scripts/publication/diagnostics.py': 'eb58f491ced56e2c8360a369faa77198632203b162811bac483031807312eb70',
 'scripts/publication/github/claim_reads.py': '7ab8c424f44fff8eafa49d3c90747580a26a3927e44b4828ee2e25073bce46ed',
 'scripts/publication/github/credentials.py': '530e3eca93485729400f07b68af6ad54465e20034f92188c0aa5244af829b2f3',
 'scripts/publication/github/general.py': '2c39a9cbf883e54322972811498655b53c468b805da42d1c1373d0efcc1958a3',
 'scripts/publication/images/application.py': '8933b5586aa2f7e4e53a99cfb66c05b4f9c983e2c17dc2741e20b2f628b0d815',
 'scripts/publication/images/controller.py': '17c814c3ac992f96d8cc054c66aa4d242a28b41901e73910ee574a637a03d1fc',
 'scripts/publication/images/lifecycle.py': 'e7f8d9a4a169aa8cd9b2d0e15f86c61c6f1c9567e5a77001f72dffd25cf62554'}


def trusted_preparation_source(source_bytes, sha):
    contracts = (PREPARATION_SOURCE_HASHES, PREPARATION_DIAGNOSTICS_SOURCE_HASHES)
    return any(all(hashlib.sha256(source_bytes(CONTROLLER['repository'], sha, path)).hexdigest() == digest
                   for path, digest in contract.items()) for contract in contracts)


RECORDED_PRE_CREDENTIAL_STOP = {
    'run_id': 52685398274, 'attempt': 1, 'job_id': 163049285329,
    'source': 'ba73d2cf60c191a98a07fb8ee0ce6cb8446cfb07',
    'log_size': 27452, 'log_sha256': 'ba24789d6b5438019ab314e7233ebc4799be7e164e6e5f5b44b1e65f1d8c794d',
}


def recorded_pre_credential_stop(frame, caller, *, source_bytes, read_log):
    """Recognize only the retained native failure before key-file creation."""
    record = RECORDED_PRE_CREDENTIAL_STOP
    if frame.get('id') != record['run_id']:
        return False
    repository = frame.get('repository', {})
    actors = (frame.get('actor', {}), frame.get('triggering_actor', {}))
    require(frame.get('run_attempt') == record['attempt'] and frame.get('head_sha') == record['source']
            and frame.get('path') == CONTROLLER['workflow'] and frame.get('event') == 'workflow_dispatch'
            and frame.get('head_branch') == 'main' and frame.get('status') == 'completed'
            and frame.get('conclusion') == 'failure' and repository.get('id') == CONTROLLER['repository_id']
            and repository.get('full_name') == CONTROLLER['repository']
            and repository.get('owner', {}).get('id') == CONTROLLER['owner_id']
            and all(actor.get('id') == CONTROLLER['owner_id'] and actor.get('login') == 'bijux' for actor in actors)
            and caller.get('id') == record['job_id'] and caller.get('run_id') == record['run_id']
            and caller.get('run_attempt') == record['attempt'] and caller.get('head_sha') == record['source']
            and caller.get('status') == 'completed' and caller.get('conclusion') == 'failure',
            'Recorded pre-credential controller identity differs')
    steps = caller.get('steps')
    require(isinstance(steps, list) and all(isinstance(row, dict) for row in steps)
            and len({row.get('number') for row in steps}) == len(steps),
            'Recorded pre-credential controller steps are incomplete or duplicated')
    required = {
        2: ('Checkout accepted controller source and history', 'success'),
        3: ('Require maintained proof verifier', 'success'),
        4: ('Execute the selected operation through the exclusive controller', 'failure'),
        5: ('Attest exact retained foundation publication claim', 'skipped'),
        6: ('Retain maintained foundation claim bundle', 'skipped'),
        7: ('Retain exact public foundation claim members', 'skipped'),
        8: ('Retain physical controller receipt without credentials', 'failure'),
    }
    by_number = {row['number']: row for row in steps}
    require(all(number in by_number and by_number[number].get('name') == name
                and by_number[number].get('status') == 'completed'
                and by_number[number].get('conclusion') == outcome
                for number, (name, outcome) in required.items())
            and trusted_preparation_source(source_bytes, record['source']),
            'Recorded pre-credential controller source or steps differ')
    require(callable(read_log), 'Recorded pre-credential stop requires its provider log')
    body = read_log()
    require(isinstance(body, bytes) and len(body) == record['log_size']
            and hashlib.sha256(body).hexdigest() == record['log_sha256']
            and b'PUBLICATION_OPERATION: preflight' in body
            and b'context = Controller(ROOT, os.environ)' in body
            and b'Complete native controller frame changed during admission' in body,
            'Recorded pre-credential provider log is unavailable or changed')
    return True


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
                if recorded_pre_credential_stop(frame, caller, source_bytes=self.source_bytes,
                        read_log=lambda: api.command(['--allow-escape-sequences',
                            'repos/bijux/bijux-iac/actions/jobs/163049285329/logs'], maximum=128 * 1024)):
                    rows = api.pages('/actions/runs/' + str(run['id']) + '/artifacts', 'artifacts')['artifacts']
                    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
                            and not any(row.get('name') == 'publication-control-52685398274-1' for row in rows),
                            'Recorded pre-credential stop has conflicting retained custody')
                    legacy.append({'run_id': run['id'], 'source_revision': sha,
                                   'receipt_observation': 'source-bound failure before App key file creation'})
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
                            artifacts=self.artifacts, reserve=api.reserve_expansion,
                            preparation_allowed=lambda: trusted_preparation_source(self.source_bytes, sha))
                        self.cache[key] = (copy.deepcopy(meta), receipt)
                require(meta == self.cache[key][0], 'Retained current controller artifact changed')
                if self.cache[key][1] == {'preparation_refusal': True}:
                    legacy.append({'run_id': run['id'], 'source_revision': sha,
                                   'receipt_observation': 'source-bound preparation refused before writer'})
                    continue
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
