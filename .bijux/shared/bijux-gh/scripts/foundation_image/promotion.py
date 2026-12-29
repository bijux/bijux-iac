"""Plan exact image promotion; trusted callbacks retain admission and uncertainty.

The history callback is live IaC dispatch accounting, never promotion approval.
Admission must bind the current native publisher and an exclusive package/version
writer across image and archive routes, held through read/copy/readback. Registries
provide no generic tag compare-and-swap: this module does not claim one.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import contracts, evidence, oci

REGISTRY_FIELDS = {'schema_version', 'target', 'authenticated', 'complete', 'state', 'digest', 'media_type', 'body'}
GUARD_FIELDS = {'status', 'dispatch_allowed', 'release_key', 'image_request_sha256', 'acknowledged_run_ids'}
PLAN_FIELDS = {'schema_version', 'operation', 'action', 'request', 'candidate', 'candidate_sha256',
               'source_ref', 'target', 'release_key', 'registry_before', 'history_guard', 'plan_sha256'}
REQUEST_FIELDS = {'schema_version', 'operation', 'profile', 'repository', 'repository_id', 'owner_id',
                  'source_revision', 'release_tag', 'version', 'destination', 'candidate_run',
                  'candidate_attempt', 'image_digest', 'platform_manifests', 'candidate_evidence_sha256'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def clone(value):
    return json.loads(evidence.canonical(value))


def hash_value(value):
    return hashlib.sha256(evidence.canonical(value)).hexdigest()


def normalized_request(value, *, operations=('promote',)):
    require(isinstance(value, dict) and set(value) == REQUEST_FIELDS and value.get('operation') in operations,
            'promotion requires the exact normalized owning request')
    contracts.request_identity(value)
    return clone(value)


def candidate_identity(value, request):
    require(isinstance(value, dict) and set(value) == {
        'schema_version', 'kind', 'subject', 'producer', 'image_digest', 'platform_manifests', 'artifacts'},
        'promotion candidate has omitted or unexpected fields')
    require(type(value['schema_version']) is int and value['schema_version'] == 1
            and value['kind'] == evidence.KIND, 'promotion candidate is not an executable image')
    require(evidence.equal(value['subject'], {key: request[key] for key in evidence.SUBJECT_FIELDS})
            and value['image_digest'] == request['image_digest']
            and evidence.equal(value['platform_manifests'], request['platform_manifests']),
            'promotion candidate source, version, package or platform digest differs')
    evidence.producer(value['producer'], request)
    require(isinstance(value['artifacts'], dict) and set(value['artifacts']) == set(evidence.ARTIFACTS),
            'promotion candidate has incomplete retained evidence descriptors')
    paths = set()
    for name, media in evidence.ARTIFACTS.items():
        row = value['artifacts'][name]
        require(isinstance(row, dict) and set(row) == {'path', 'sha256', 'size', 'media_type'},
                'promotion candidate evidence descriptor is incomplete')
        contracts.relative_file(row['path'])
        require(row['path'] not in paths and row['media_type'] == media
                and isinstance(row['sha256'], str) and re.fullmatch(r'[a-f0-9]{64}', row['sha256'])
                and type(row['size']) is int and 0 < row['size'] <= contracts.MAX_LAYOUT_BYTES,
                'promotion candidate evidence identity is invalid')
        paths.add(row['path'])
    require(len(evidence.canonical(value)) <= contracts.MAX_EVIDENCE_BYTES
            and hash_value(value) == request['candidate_evidence_sha256'],
            'promotion candidate semantic evidence hash differs from the request')
    return clone(value)


def registry_fact(value, request, *, require_present=False):
    """Only explicit authenticated absence qualifies; 403/404 ambiguity stays held."""
    target = request['destination'] + ':' + request['release_tag']
    # complete covers all referenced executable objects, not just one HTTP root response.
    require(isinstance(value, dict) and set(value) == REGISTRY_FIELDS
            and type(value['schema_version']) is int and value['schema_version'] == 1
            and value['target'] == target and value['authenticated'] is True and value['complete'] is True,
            'registry readback is unavailable, incomplete or bound to another package/version')
    require(value['state'] in ('absent', 'present'), 'registry absence was not positively authenticated')
    if value['state'] == 'absent':
        require(not require_present and value['digest'] is None and value['media_type'] is None and value['body'] is None,
                'registry absence contradicts a required complete image readback')
        return clone(value)
    require(value['digest'] == request['image_digest'] and isinstance(value['media_type'], str)
            and value['media_type'] in oci.INDEX_TYPES,
            'version is already bound to different, unowned or archive bytes')
    root = oci.oci_document(value['body'].encode('utf-8') if isinstance(value['body'], str) else b'', value['digest'])
    require(root.get('mediaType') == value['media_type'] and not root.get('artifactType') and not root.get('subject'),
            'registry root is not the tested executable image index')
    members = root.get('manifests')
    require(isinstance(members, list) and len(members) == len(request['platform_manifests']),
            'registry readback has an incomplete executable platform population')
    observed = {}
    for row in members:
        oci.descriptor(row, media_types=oci.MANIFEST_TYPES)
        platform = row.get('platform')
        require(isinstance(platform, dict), 'registry platform identity is unavailable')
        key = str(platform.get('os')) + '/' + str(platform.get('architecture'))
        require(key not in observed, 'registry root duplicates a platform')
        observed[key] = row['digest']
    require(evidence.equal(observed, request['platform_manifests']), 'registry root substitutes the tested platform graph')
    return clone(value)


def history_guard(request, read_history):
    require(callable(read_history), 'promotion requires a live request-bound retained-history callback')
    value = read_history(clone(request))
    key = {'repository_id': request['repository_id'], 'destination': request['destination'], 'release_tag': request['release_tag']}
    require(isinstance(value, dict) and set(value) == GUARD_FIELDS
            and value['status'] in ('unclaimed', 'already-dispatched')
            and type(value['dispatch_allowed']) is bool
            and value['dispatch_allowed'] == (value['status'] == 'unclaimed')
            and evidence.equal(value['release_key'], key)
            and value['image_request_sha256'] == contracts.request_sha256(request),
            'retained controller dispatch history differs from the exact image request')
    ids = value['acknowledged_run_ids']
    require(isinstance(ids, list) and len(ids) <= 256 and all(type(item) is int and item > 0 for item in ids)
            and len(set(ids)) == len(ids)
            and bool(ids) == (value['status'] == 'already-dispatched'),
            'retained controller dispatch acknowledgment population is contradictory')
    return clone(value)


def plan(request, candidate, *, registry, history):
    """Recheck semantic identity after the caller authenticates complete evidence.

    The caller first runs evidence.candidate with independently authenticated native
    producer facts and retained artifact bytes; this planner does not authenticate
    provider data, accept a serialized guard as authority or infer operator review.
    """
    request = normalized_request(request)
    candidate = candidate_identity(candidate, request)
    before = registry_fact(registry, request)
    guard = history_guard(request, history)
    value = {'schema_version': 1, 'operation': 'promote-executable-image',
             'action': 'copy' if before['state'] == 'absent' else 'verify-existing',
             'request': request, 'candidate': candidate, 'candidate_sha256': hash_value(candidate),
             'source_ref': 'oci-layout@' + request['image_digest'],
             'target': request['destination'] + ':' + request['release_tag'],
             'release_key': guard['release_key'], 'registry_before': before, 'history_guard': guard}
    return {**value, 'plan_sha256': hash_value(value)}


def execute(proposal, *, read_registry, read_history, admit, claim, retain, copy_digest, verify_ack=None):
    """Callbacks are source-owned capabilities, never candidate fields or env flags.

    claim must durably exclude every image/archive publisher of this package/version.
    A previously claimed or uncertain intent must refuse; only independent recovery
    can settle it. verify_ack authenticates successful image promotion, not dispatch.
    """
    require(isinstance(proposal, dict) and set(proposal) == PLAN_FIELDS
            and type(proposal['schema_version']) is int and proposal['schema_version'] == 1
            and proposal['operation'] == 'promote-executable-image'
            and proposal['action'] in ('copy', 'verify-existing'), 'promotion plan identity is missing or malformed')
    value = {key: body for key, body in proposal.items() if key != 'plan_sha256'}
    require(proposal['plan_sha256'] == hash_value(value), 'promotion plan was changed after review')
    for callback in (read_registry, read_history, admit, claim, retain, copy_digest):
        require(callable(callback), 'promotion requires source-owned admission, exclusive claim and retained transport callbacks')
    proposal = clone(proposal)
    fresh = plan(proposal['request'], proposal['candidate'], registry=read_registry(proposal['target']), history=read_history)
    require(evidence.equal(fresh, proposal), 'promotion inputs, registry slot or history changed after planning')
    require(admit(clone(proposal)) is True, 'current native publisher admission was not positively verified')
    if proposal['action'] == 'verify-existing':
        require(callable(verify_ack) and verify_ack(clone(proposal), clone(fresh['history_guard']), clone(fresh['registry_before'])) is True,
                'existing image lacks independently authenticated successful promotion acknowledgment')
        after = plan(proposal['request'], proposal['candidate'], registry=read_registry(proposal['target']), history=read_history)
        require(evidence.equal(after, proposal), 'existing image or retained history changed during acknowledgment verification')
        return {'schema_version': 1, 'status': 'noop', 'plan_sha256': proposal['plan_sha256'],
                'target': proposal['target'], 'image_digest': proposal['request']['image_digest'],
                'promotion_acknowledgment_verified': True, 'rebuilt': False}
    intent = {'schema_version': 1, 'state': 'intent', 'plan_sha256': proposal['plan_sha256'],
              'target': proposal['target'], 'image_digest': proposal['request']['image_digest'],
              'candidate_sha256': proposal['candidate_sha256'], 'retry_allowed': False}
    phase = 'exclusive-claim'
    try:
        require(claim(clone(proposal)) is True, 'exclusive durable package/version intent was not positively acquired; no copy attempted')
        phase = 'intent-retention'
        require(retain(clone(intent)) is True, 'promotion intent retention is unconfirmed')
        phase = 'final-before-image'
        final = plan(proposal['request'], proposal['candidate'], registry=read_registry(proposal['target']), history=read_history)
        require(evidence.equal(final, proposal), 'package/version or history changed after exclusive claim')
        require(admit(clone(proposal)) is True, 'current native publisher admission changed before the copy')
        phase = 'digest-copy'
        require(copy_digest(proposal['source_ref'], proposal['target'], expected_before=clone(final['registry_before'])) is True,
                'exact digest copy completion is unconfirmed')
        phase = 'registry-readback'
        after = registry_fact(read_registry(proposal['target']), proposal['request'], require_present=True)
        guard = history_guard(proposal['request'], read_history)
        require(evidence.equal(guard, proposal['history_guard']), 'retained dispatch history changed during promotion')
        phase = 'acknowledgment-retention'
        acknowledgment = {**intent, 'state': 'acknowledged', 'registry_after': after,
                           'history_guard': guard, 'source_ref': proposal['source_ref']}
        require(retain(acknowledgment) is True, 'verified promotion acknowledgment retention is unconfirmed')
        return {'schema_version': 1, 'status': 'promoted', 'plan_sha256': proposal['plan_sha256'],
                'target': proposal['target'], 'image_digest': proposal['request']['image_digest'],
                'registry_after': after, 'rebuilt': False,
                'publication_model': 'exclusive source-owned image/archive publisher; no registry atomic-CAS claim'}
    except BaseException as error:
        unknown = {**intent, 'state': 'unknown', 'phase': phase, 'error_kind': type(error).__name__}
        try:
            retain(unknown)
        except BaseException:
            pass  # The already durable claim/intent remains unresolved; never infer release.
        raise


RECEIPT_FIELDS = {'schema_version','kind','status','request','request_sha256','candidate_sha256',
                  'claim_sha256','publisher','registry_after','result'}


def publisher(request, run, attempt):
    require(type(run) is int and run>0 and type(attempt) is int and attempt>0, 'promotion receipt needs exact native publisher identity')
    return {'repository':request['repository'],'repository_id':request['repository_id'],'owner_id':request['owner_id'],
            'workflow':'.github/workflows/release-foundation-image.yml','source_revision':request['source_revision'],
            'run_id':run,'attempt':attempt}


def verify_receipt(value, *, request, expected_publisher, claim_sha256, registry):
    """Pure data binding; the caller authenticates actual job, claim and artifact."""
    normalized_request(request)
    require(isinstance(value,dict) and set(value)==RECEIPT_FIELDS
            and type(value['schema_version']) is int and value['schema_version']==1
            and value['kind']=='foundation-image-promotion' and value['status'] in {'promoted','noop'},
            'promotion receipt is incomplete or has no confirmed terminal result')
    require(evidence.equal(value['request'],request) and value['request_sha256']==contracts.request_sha256(request)
            and value['candidate_sha256']==request['candidate_evidence_sha256'],
            'promotion receipt differs from the exact admitted candidate request')
    require(isinstance(claim_sha256,str) and re.fullmatch(r'[a-f0-9]{64}',claim_sha256)
            and value['claim_sha256']==claim_sha256,'promotion receipt does not bind its authenticated controller claim')
    require(isinstance(expected_publisher,dict) and set(expected_publisher)==set(publisher(request,1,1))
            and evidence.equal(expected_publisher,publisher(request,expected_publisher['run_id'],expected_publisher['attempt']))
            and evidence.equal(value['publisher'],expected_publisher),
            'promotion receipt differs from the actual source-owned native publisher')
    fresh=registry_fact(registry,request,require_present=True)
    require(evidence.equal(value['registry_after'],fresh),'promotion receipt differs from fresh complete registry readback')
    result=value['result']
    require(isinstance(result,dict) and result.get('status')==value['status'] and result.get('rebuilt') is False
            and result.get('image_digest')==request['image_digest']
            and result.get('target')==request['destination']+':'+request['release_tag'],
            'promotion receipt has a conflicting digest, destination or rebuilt payload')
    return clone(value)
