"""Derive current foundation proof policy from immutable owning workflow source.

Readers, structural parser and public trust roots are independently installed
capabilities. Producer artifacts never select executable source or trust policy.
"""
from __future__ import annotations

import base64
import copy
import hashlib
from pathlib import Path
import re
import zlib

from scripts.governance.transition.github.proof_transport import build_closure
from scripts.io.json import strict_json
from scripts.publication.github import source as standard
from scripts.standards.source import commit_id, ordinary, require
from scripts.validation.github import collector, verification as infrastructure
from scripts.validation.github.common import contracts as common_contracts
from scripts.validation.github.common import verification as common

REPOSITORIES = {'bijux-std': 1212849789, 'bijux-iac': 1223469411}
OWNER = 222414480
ROLES = {
    'standards': ('.github/workflows/bijux-std.yml', '.github/workflows/producer-signing.yml',
                  'std / origin / execution origin'),
    'infrastructure': ('.github/workflows/github-governance-plan.yml',
                       '.github/workflows/infrastructure-origin.yml', 'iac / origin / execution origin'),
    'common': (common_contracts.ROOT_PATH, common_contracts.CALLEE_PATH, common_contracts.SIGNER),
}
_CAPABILITY = object()


def positive(value):
    return type(value) is int and value > 0


def current(api, repository, sha):
    require(getattr(api, 'repository', None) == repository, 'Source reader belongs to another repository')
    head = api.request('/commits/main')
    require(isinstance(head, dict) and head.get('sha') == sha
            and isinstance(head.get('parents'), list) and len(head['parents']) == 2
            and all(isinstance(row, dict) and re.fullmatch('[a-f0-9]{40}', str(row.get('sha')))
                    for row in head['parents'])
            and api.request('/branches/main').get('protected') is True,
            'Source must remain its current protected normal-merge main')


def workflow(api, path):
    value = api.request('/actions/workflows/' + path.rsplit('/', 1)[-1])
    require(isinstance(value, dict) and positive(value.get('id'))
            and value.get('path') == path and value.get('state') == 'active',
            'Exact active source-owned workflow identity is unavailable')
    return value['id']


def latest(api, workflow_id, sha, events, *, image_candidate=False):
    require(type(image_candidate) is bool, 'Explicit candidate role selection required')
    rows = api.pages('/actions/workflows/' + str(workflow_id) + '/runs', 'workflow_runs')['workflow_runs']
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows),
            'Complete source role population is unavailable')
    matching = [row for row in rows if row.get('head_sha') == sha
                and row.get('head_branch') == 'main' and row.get('event') in events]
    require(matching and all(positive(row.get('id')) and positive(row.get('run_number')) for row in matching)
            and len({row['id'] for row in matching}) == len(matching),
            'Unique current source role executions are unavailable')
    if image_candidate:
        from scripts.publication.credentials import ACTOR, ACTOR_ID
        candidates = []
        for row in matching:
            if row.get('actor', {}).get('id') == ACTOR_ID:
                require(all(type(row.get(key, {}).get('id')) is int and row[key]['id'] == ACTOR_ID
                            and row[key].get('login') == ACTOR and row[key].get('type') == 'Bot'
                            for key in ('actor', 'triggering_actor'))
                        and row.get('workflow_id') == workflow_id
                        and row.get('repository', {}).get('id') == REPOSITORIES[api.repository.split('/')[1]]
                        and row.get('path') == '.github/workflows/release-foundation-image.yml',
                        'Candidate catalogue has ambiguous publication App identity')
                continue
            candidates.append(row)
        matching = candidates
    require(matching, 'Unique current source role executions are unavailable')
    return max(matching, key=lambda row: (row['run_number'], row['id']))


def frame(api, repository, sha, run_id, attempt, path, workflow_id, events, *, image_candidate=False):
    require(type(image_candidate) is bool and (not image_candidate or
            path == '.github/workflows/release-foundation-image.yml' and events == {'workflow_dispatch'}),
            'Candidate role selection requires its exact source-owned manual workflow')
    value = api.snapshot(run_id); repo = value['repository']; run = value['run']
    name = repository.split('/')[1]
    require(repo.get('full_name') == repository and type(repo.get('id')) is int
            and repo['id'] == REPOSITORIES[name] and repo.get('owner', {}).get('id') == OWNER
            and repo.get('default_branch') == 'main' and repo.get('private') is False
            and repo.get('archived') is False and repo.get('disabled') is False,
            'Source native repository ownership or public custody differs')
    require(type(run.get('id')) is int and run['id'] == run_id
            and type(run.get('run_attempt')) is int and run['run_attempt'] == attempt
            and run.get('repository', {}).get('id') == REPOSITORIES[name]
            and run.get('head_sha') == sha and run.get('head_branch') == 'main'
            and run.get('event') in events and run.get('path') == path
            and run.get('workflow_id') == workflow_id
            and run.get('status') == 'completed' and run.get('conclusion') == 'success',
            'Source highest completed native attempt, event, path or source differs')
    if run['event'] == 'workflow_dispatch':
        require(run.get('actor', {}).get('id') == OWNER
                and run.get('triggering_actor', {}).get('id') == OWNER,
                'Manual source proof requires its actual owning operator')
    require(latest(api, workflow_id, sha, events, image_candidate=image_candidate)['id'] == run_id,
            'A newer source execution supersedes the selected role, including failure')
    return value


def policy(source_bytes, parser, repository, sha, role, workflow_id, trust_sha):
    path, callee, signer_name = ROLES[role]
    body = source_bytes(repository, sha, path); document = parser(body)
    require(isinstance(document, dict) and isinstance(document.get('jobs'), dict),
            'Accepted source root must have a structural job graph')
    candidates = []
    for job in document['jobs'].values():
        require(isinstance(job, dict), 'Source workflow job is malformed')
        if 'uses' in job:
            match = re.fullmatch(re.escape(repository + '/' + callee) + '@([a-f0-9]{40})', str(job['uses']))
            if match:
                candidates.append(match.group(1))
    require(len(candidates) == 1, 'Source root requires one literal same-owner immutable signer callee')
    revision = candidates[0]
    signer_body = source_bytes(repository, revision, callee)
    graph = build_closure(source_bytes, parser,
        {'kind': 'root', 'repository': repository, 'revision': sha, 'path': path},
        {'kind': 'workflow', 'repository': repository, 'revision': revision, 'path': callee})
    return {'repository': repository, 'repository_id': REPOSITORIES[repository.split('/')[1]],
        'owner_id': OWNER, 'workflow_id': workflow_id, 'root_path': path,
        'root_sha256': hashlib.sha256(body).hexdigest(), 'signer_repository': repository,
        'signer_repository_id': REPOSITORIES[repository.split('/')[1]], 'signer_owner_id': OWNER,
        'signer_path': callee, 'signer_revision': revision,
        'signer_sha256': hashlib.sha256(signer_body).hexdigest(), 'signer_job_name': signer_name,
        'role': 'existing-main', 'source_ref': 'refs/heads/main', 'context_source_revision': sha,
        'accepted_policy_revision': sha, 'trusted_root_sha256': trust_sha, 'closure': graph,
        'tested_source': {'repository': repository, 'repository_id': REPOSITORIES[repository.split('/')[1]],
                          'owner_id': OWNER, 'revision': sha}}, document, parser(signer_body)


def infrastructure_config(document):
    """Read only the hash-bound data member of the immutable sealed callee."""
    require(isinstance(document, dict) and isinstance(document.get('jobs'), dict), 'Sealed callee is unavailable')
    steps = [step for job in document['jobs'].values() for step in job.get('steps', [])]
    chunks = {}; checks = []
    pattern = r"cat > artifacts/native-infrastructure/origin/transport/part-([0-9]+) <<'BIJUX_SOURCE'\n([A-Za-z0-9+/=]+)\nBIJUX_SOURCE"
    for step in steps:
        text = step.get('run', '')
        for number, encoded in re.findall(pattern, text):
            require(int(number) not in chunks, 'Duplicate sealed source transport member')
            chunks[int(number)] = encoded
        if 'compressed=base64.b64decode(encoded,validate=True)' in text:
            checks.append(text)
    require(chunks and len(chunks) <= 256 and set(chunks) == set(range(len(chunks))) and len(checks) == 1,
            'Complete sealed infrastructure transport is unavailable')
    require(sum(map(len, chunks.values())) <= 8 * 1024 * 1024, 'Sealed transport exceeds its byte bound')
    raw = base64.b64decode(''.join(chunks[index] for index in range(len(chunks))), validate=True)
    compressed_check = re.findall(r"assert len\(compressed\)==([0-9]+) and hashlib.sha256\(compressed\).hexdigest\(\)=='([a-f0-9]{64})'", checks[0])
    body_check = re.findall(r"assert len\(body\)==([0-9]+) and hashlib.sha256\(body\).hexdigest\(\)=='([a-f0-9]{64})'", checks[0])
    require(len(compressed_check) == len(body_check) == 1
            and len(raw) == int(compressed_check[0][0])
            and hashlib.sha256(raw).hexdigest() == compressed_check[0][1], 'Sealed compressed source identity differs')
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    body = decoder.decompress(raw, 4 * 1024 * 1024 + 1)
    require(len(body) <= 4 * 1024 * 1024 and decoder.eof and not decoder.unused_data
            and len(body) == int(body_check[0][0]) and hashlib.sha256(body).hexdigest() == body_check[0][1],
            'Sealed complete source data identity differs or exceeds its bound')
    packet = strict_json(body, max_bytes=4 * 1024 * 1024)
    require(isinstance(packet, dict) and set(packet) == {'files', 'sha256'}
            and isinstance(packet['files'], dict) and isinstance(packet['sha256'], dict)
            and set(packet['files']) == set(packet['sha256']) and 0 < len(packet['files']) <= 1000,
            'Sealed source data inventory differs')
    files = {}
    for name, encoded in packet['files'].items():
        require(isinstance(name, str) and re.fullmatch('[A-Za-z0-9_./-]+', name)
                and all(part not in {'', '.', '..'} for part in name.split('/'))
                and isinstance(encoded, str), 'Sealed source member is malformed')
        value = base64.b64decode(encoded, validate=True)
        require(hashlib.sha256(value).hexdigest() == packet['sha256'][name], 'Sealed source member digest differs')
        files[name] = value
    require('accepted-contract.json' in files, 'Sealed infrastructure contract is unavailable')
    return collector.contract(strict_json(files['accepted-contract.json']))


def common_config(document):
    values = [job.get('env', {}).get('BIJUX_PRODUCER_CONFIG') for job in document['jobs'].values()
              if 'BIJUX_PRODUCER_CONFIG' in job.get('env', {})]
    require(values and all(isinstance(value, str) and value == values[0] for value in values),
            'Common source root has missing or conflicting execution contracts')
    config = common_contracts.validate(strict_json(values[0].encode()))
    require(config['execution']['mode'] == 'production-qualification-only' and config['tested_revision'] is None,
            'Common source cannot borrow isolated qualification identity')
    return config


def admit(root, name, sha, run_id, attempt, *, api, source_bytes, metadata, modules, parser,
          trusted_root, trusted_root_sha256, _capture=None):
    """Verify complete current source roles; success grants no publisher authority."""
    require(name in REPOSITORIES and positive(run_id) and positive(attempt), 'Exact foundation source invocation required')
    commit_id(sha)
    require(callable(parser) and callable(source_bytes) and callable(metadata)
            and hasattr(source_bytes, 'reader') and callable(getattr(source_bytes, 'many', None)),
            'Installed bounded source and structural parser capabilities required')
    require(isinstance(trusted_root_sha256, str) and re.fullmatch('[a-f0-9]{64}', trusted_root_sha256),
            'Independently installed public trust digest required')
    trust = ordinary(trusted_root)
    require(trust.stat().st_size <= 1024 * 1024
            and hashlib.sha256(trust.read_bytes()).hexdigest() == trusted_root_sha256,
            'Installed source trust bytes differ from the independently accepted digest')
    repository = 'bijux/' + name
    current(api, repository, sha)
    roles = ['standards'] if name == 'bijux-std' else ['infrastructure', 'common']
    selected = {}; configurations = {}; profiles = {}; frames = {}
    for role in roles:
        path = ROLES[role][0]; identifier = workflow(api, path)
        events = {'push', 'workflow_dispatch'} if role == 'standards' else {'workflow_dispatch'}
        selected_id, selected_attempt = run_id, attempt
        if role == 'common':
            candidate = latest(api, identifier, sha, events)
            selected_id = candidate['id']
            selected_attempt = api.snapshot(selected_id)['run'].get('run_attempt')
            require(positive(selected_attempt), 'Exact highest common attempt is unavailable')
        frames[role] = frame(api, repository, sha, selected_id, selected_attempt, path, identifier, events)
        selected[role] = (selected_id, selected_attempt, identifier, events)
        owned, document, signer = policy(source_bytes, parser, repository, sha, role, identifier, trusted_root_sha256)
        profiles[role] = {'admission': 'production-qualification-only' if role == 'common'
                          else 'independently-qualified-production', 'policy': owned, 'trusted_root': str(trust)}
        if role != 'standards':
            configurations[role] = infrastructure_config(signer) if role == 'infrastructure' else common_config(document)
            pin = source_bytes(repository, sha, '.github/standards/bijux-std.sha').decode().strip()
            require(configurations[role]['standard'] == commit_id(pin), 'Source contract differs from its owning accepted Std pin')
    results = {}; measurements = {}
    for role in roles:
        selected_id, selected_attempt, _, _ = selected[role]
        keywords = dict(api=api, source_bytes=source_bytes, metadata=metadata, modules=modules, parser=parser)
        if role == 'standards':
            # The maintained Std consumer requires trust storage within controller custody.
            profile = copy.deepcopy(profiles[role]); profile['trusted_root'] = str(trust.relative_to(Path(root).resolve()))
            results[role] = standard.verify_family(root, name, sha, selected_id, selected_attempt, profile, **keywords)
        elif role == 'infrastructure':
            results[role] = infrastructure.verify(root, profiles[role], selected_id, selected_attempt,
                config=configurations[role], **keywords)
        else:
            results[role] = common.observe(root, profiles[role], selected_id, selected_attempt,
                config=configurations[role], **keywords)
        measurements[role] = results[role].pop('observation', None)
    # A later role's bounded observation must not make the first role stale.
    current(api, repository, sha)
    for role in roles:
        selected_id, selected_attempt, identifier, events = selected[role]
        require(workflow(api, ROLES[role][0]) == identifier
                and frame(api, repository, sha, selected_id, selected_attempt, ROLES[role][0], identifier, events) == frames[role],
                'Complete source family changed during independent role verification')
    require(hashlib.sha256(ordinary(trust).read_bytes()).hexdigest() == trusted_root_sha256,
            'Installed trust bytes changed during source verification')
    result = {'status': 'admitted', 'provider': 'github', 'scope': 'source', 'repository': repository,
        'commit': sha, 'run_id': run_id, 'attempt': attempt, 'proof_roles': results,
        'observation': {'combined': api.observation(), 'roles': measurements}, 'application_ready': False, 'remote_writes': False,
        'publication_authorization': False}
    if _capture is not None:
        require(callable(_capture), 'Only the owning invocation may retain its native source frames')
        _capture(copy.deepcopy(frames), copy.deepcopy(selected))
    return result


class VerifiedSource:
    """Reuse immutable verification, while reobserving every mutable native fact."""
    def __init__(self, result, frames, selected, *, api, trust, trust_sha, token):
        require(token is _CAPABILITY, 'Saved source verdicts cannot construct live admission')
        self.result = copy.deepcopy(result); self.frames = frames; self.selected = selected
        self.api = api; self.trust = trust; self.trust_sha = trust_sha
        from scripts.publication.images.request import canonical
        self.value = {key: copy.deepcopy(body) for key, body in result.items() if key not in {'proof_roles', 'observation'}}
        self.value['proof_roles'] = {role: {'run_id': frames[role]['run']['id'],
            'attempt': frames[role]['run']['run_attempt'], 'workflow_id': frames[role]['run']['workflow_id'],
            'root_path': ROLES[role][0], 'proof_sha256': hashlib.sha256(canonical(body)).hexdigest()}
            for role, body in result['proof_roles'].items()}

    def summary(self):
        return copy.deepcopy(self.value)

    def fresh(self):
        repository = self.value['repository']; sha = self.value['commit']
        current(self.api, repository, sha)
        for role, (run_id, attempt, identifier, events) in self.selected.items():
            require(workflow(self.api, ROLES[role][0]) == identifier
                    and frame(self.api, repository, sha, run_id, attempt, ROLES[role][0], identifier, events) == self.frames[role],
                    'Current source proof native family or highest role changed before publication')
        require(hashlib.sha256(ordinary(self.trust).read_bytes()).hexdigest() == self.trust_sha,
                'Independently installed source trust changed before publication')
        return self.summary()


def prepare(*args, **keywords):
    """Run maintained verification once, then retain only invocation-local freshness."""
    captured = {}
    def collect(frames, selected): captured.update(frames=frames, selected=selected)
    require('_capture' not in keywords, 'Source frame capture belongs to the owning verification invocation')
    result = admit(*args, **keywords, _capture=collect)
    return VerifiedSource(result, captured['frames'], captured['selected'], api=keywords['api'],
        trust=keywords['trusted_root'], trust_sha=keywords['trusted_root_sha256'], token=_CAPABILITY)
