"""Closed executable-image profiles and the manual candidate/promotion interface."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import PurePosixPath

from .oci import MAX_JSON as MAX_EVIDENCE_BYTES, MAX_BLOB as MAX_BLOB_BYTES, MAX_TOTAL as MAX_LAYOUT_BYTES
from consumer.declaration import unique_object
from consumer.runtime.contracts import OWNER_ID, PLATFORMS, PRODUCER, PROFILES as CONSUMERS, digest, revision

WORKFLOW = PRODUCER.rsplit('/', 1)[1].removesuffix('.yml')
OPERATIONS = ('candidate', 'bootstrap', 'promote', 'repair-mapping')
FIELDS = ('operation', 'accepted_commit', 'release_tag', 'candidate_run', 'candidate_attempt',
          'image_digest', 'platform_manifests_json', 'candidate_evidence_sha256')
PROMOTION_FIELDS = FIELDS[3:]

_TOOLING = {
    'standards': {
        'context': {'kind': 'directory', 'command': ['python3', '-I', 'images/standards/context.py'],
                    'revision_argument': '--revision', 'output_argument': '--output'},
        'source_version': ['python3', '-E', '-s', '-B', 'shared/bijux-checks/bijux-std.py', 'version'],
        'entrypoint': ['python', '-I', '/opt/bijux-std/entrypoint.py'],
        'license_paths': ['/usr/share/licenses/bijux-std/LICENSE', '/usr/share/licenses/bijux-std/NOTICE'],
    },
    'governance-read-only': {
        'context': {'kind': 'tar', 'command': ['python3', '-E', '-s', '-B', '-m', 'scripts.images.consumer_manifest'],
                    'revision_argument': '--revision', 'output_argument': '--archive'},
        'source_version': ['python3', '-E', '-s', '-B', '-m', 'scripts.consumer', 'version'],
        'entrypoint': ['python', '-I', '-m', 'scripts.consumer'],
        'license_paths': ['/usr/share/licenses/bijux-iac/LICENSE'],
    },
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def profile(repository: str, repository_id=None, owner_id=OWNER_ID) -> dict:
    matches = [(name, row) for name, row in CONSUMERS.items() if row['repository'] == repository]
    require(len(matches) == 1, 'executable image capability belongs only to the two foundation repositories')
    name, row = matches[0]
    if repository_id is not None:
        require(type(repository_id) is int and repository_id == row['repository_id'], 'image repository numeric identity differs')
    require(type(owner_id) is int and owner_id == OWNER_ID, 'image owner numeric identity differs')
    return {'schema_version': 1, 'profile': name, 'repository': repository,
            'repository_id': row['repository_id'], 'owner_id': OWNER_ID,
            'source_url': 'https://github.com/' + repository, 'destination': row['image'],
            'workflow': PRODUCER, 'interface': 1, 'platforms': list(PLATFORMS),
            'version_command': ['version'], 'user': '65532:65532', 'license': 'MIT',
            **copy.deepcopy(_TOOLING[name])}


def semantic_version(tag: str) -> str:
    require(isinstance(tag, str) and re.fullmatch(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', tag),
            'foundation release_tag requires one exact stable vMAJOR.MINOR.PATCH')
    return tag[1:]


def positive_string(value, label):
    require(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,19}', value), label + ' requires a positive native decimal identity')
    return int(value)


def inputs(value, repository: str, *, repository_id=None, signer_revision=None) -> dict:
    owned = profile(repository, repository_id)
    require(isinstance(value, dict) and set(value) == set(FIELDS) and all(isinstance(v, str) for v in value.values()),
            'image dispatch inputs have omitted, unexpected or non-string fields')
    require(value['operation'] in OPERATIONS, 'unsupported executable-image operation')
    require(value['operation'] == 'repair-mapping' or signer_revision is None,
            'ordinary image operations cannot carry a separate repair signer')
    revision(value['accepted_commit']); version = semantic_version(value['release_tag'])
    result = {'schema_version': 1, 'operation': value['operation'], 'profile': owned['profile'],
              'repository': repository, 'repository_id': owned['repository_id'], 'owner_id': owned['owner_id'],
              'source_revision': value['accepted_commit'], 'release_tag': value['release_tag'],
              'version': version, 'destination': owned['destination']}
    if value['operation'] == 'candidate':
        require(all(value[name] == '' for name in PROMOTION_FIELDS), 'read-only candidate cannot carry promotion authority or a borrowed producer')
        return result
    result['candidate_run'] = positive_string(value['candidate_run'], 'candidate_run')
    result['candidate_attempt'] = positive_string(value['candidate_attempt'], 'candidate_attempt')
    result['image_digest'] = digest(value['image_digest'])
    require(len(value['platform_manifests_json'].encode()) <= 4096, 'platform manifest input exceeds its bound')
    try:
        platforms = json.loads(value['platform_manifests_json'], object_pairs_hook=unique_object)
    except (ValueError, UnicodeError) as error:
        raise ValueError('platform manifest input is not a closed JSON object') from error
    require(isinstance(platforms, dict) and set(platforms) == set(owned['platforms']),
            'promotion requires the exact complete supported platform population')
    for body in platforms.values():
        digest(body)
    require(len(set(platforms.values())) == len(platforms), 'different platforms cannot borrow one platform manifest')
    require(re.fullmatch(r'[a-f0-9]{64}', value['candidate_evidence_sha256']),
            'candidate evidence requires its exact semantic JSON SHA256, not an artifact name or short digest')
    result.update(platform_manifests=platforms, candidate_evidence_sha256=value['candidate_evidence_sha256'])
    if value['operation'] == 'repair-mapping':
        revision(signer_revision)
        result['signer_revision'] = signer_revision
        from . import mapping_recovery
        mapping_recovery.recorded(result)
    return result


def dispatch_inputs() -> dict:
    descriptions = {
        'operation': 'Build/test, bootstrap, promote, or repair only the recorded immutable mapping without image writes',
        'accepted_commit': 'Full accepted GitHub source commit; never a mutable ref',
        'release_tag': 'Stable vMAJOR.MINOR.PATCH matching the actual tool version',
        'candidate_run': 'Exact completed candidate workflow run; bootstrap/promotion only',
        'candidate_attempt': 'Exact completed candidate attempt; bootstrap/promotion only',
        'image_digest': 'Exact tested OCI index or platform-leaf digest; bootstrap/promotion only',
        'platform_manifests_json': 'Complete platform-to-manifest map; bootstrap/promotion only',
        'candidate_evidence_sha256': 'Exact candidate evidence JSON file hash, distinct from outer artifact ZIP digest',
    }
    result = {name: {'description': descriptions[name], 'type': 'string',
                     'required': name not in PROMOTION_FIELDS, **({'default': ''} if name in PROMOTION_FIELDS else {})}
              for name in FIELDS}
    result['operation'].update(type='choice', default='candidate', options=list(OPERATIONS))
    return result


def artifact_names(run: int, attempt: int) -> dict:
    require(type(run) is int and run > 0 and type(attempt) is int and attempt > 0,
            'image artifact names require actual positive native run/attempt identities')
    suffix = str(run) + '-' + str(attempt)
    return {'evidence': 'foundation-image-evidence-' + suffix,
            'layout': 'foundation-image-layout-' + suffix}


def relative_file(value):
    require(isinstance(value, str) and 0 < len(value) <= 512 and '\\' not in value and not any(ord(c) < 32 for c in value),
            'image evidence path requires a bounded canonical relative name')
    path = PurePosixPath(value)
    require(not path.is_absolute() and path.as_posix() == value and all(p not in ('.', '..') for p in path.parts),
            'image evidence path is outside its own artifact')
    return value


def request_identity(request):
    """Exact shared dispatch identity; history reduction does not authenticate it."""
    require(isinstance(request, dict), 'image request requires normalized owning inputs')
    raw = {name: '' for name in FIELDS}
    raw.update(operation=request.get('operation'), accepted_commit=request.get('source_revision'),
               release_tag=request.get('release_tag'))
    if request.get('operation') in {'bootstrap', 'promote', 'repair-mapping'}:
        raw.update(candidate_run=str(request.get('candidate_run')), candidate_attempt=str(request.get('candidate_attempt')),
                   image_digest=request.get('image_digest'),
                   platform_manifests_json=json.dumps(request.get('platform_manifests'), sort_keys=True, separators=(',', ':')),
                   candidate_evidence_sha256=request.get('candidate_evidence_sha256'))
    normalized = inputs(raw, request.get('repository'), repository_id=request.get('repository_id'),
                        signer_revision=request.get('signer_revision'))
    require(json.dumps(normalized, sort_keys=True, separators=(',', ':'), allow_nan=False)
            == json.dumps(request, sort_keys=True, separators=(',', ':'), allow_nan=False),
            'image request differs from its normalized owning dispatch inputs')
    return {'schema_version': 1, 'repository': request['repository'].split('/')[1],
            'workflow': WORKFLOW, 'inputs': raw, 'subject': normalized}


def request_sha256(request):
    return hashlib.sha256(json.dumps(request_identity(request), sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode()).hexdigest()
