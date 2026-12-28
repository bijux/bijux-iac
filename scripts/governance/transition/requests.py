"""Seal expiring, source-bound review requests without granting execution."""
from __future__ import annotations
import copy
import hashlib
import re
import time
from scripts.governance.transition.github.admission import TARGETS, canonical, require
from scripts.io.json import MAX_JSON_BYTES

FOUNDATIONS={'bijux/bijux-std','bijux/bijux-iac'}
SOURCES={'bijux/bijux-std','bijux/bijux-iac'}
FOUNDATION_OPERATIONS={'freeze-admission','restore-admission','freeze-gitlab-writers',
            'restore-gitlab-writers','fence-ci-runtime','restore-ci-runtime',
            'quarantine-workflows','enable-read-only-validation','install-native-policy',
            'restrict-validation-permissions','enable-validation-workflow','disable-validation-execution',
            'remove-prospective-native-policy',
            'freeze-native-policy','retire-legacy-admission',
            'install-validation-event-policy','remove-validation-event-policy'}
ISOLATED_OPERATIONS={'install-rehearsal-history','install-rehearsal-legacy','freeze-rehearsal-legacy',
               'restore-rehearsal-legacy','install-rehearsal-native','remove-rehearsal-native',
               'retire-rehearsal-legacy','freeze-rehearsal-native'}
OUTCOME_OPERATIONS={'reconcile-native-policy-effect'}
POLICY_OPERATIONS={'admit-production-proof-policy'}
OPERATIONS=FOUNDATION_OPERATIONS|ISOLATED_OPERATIONS|OUTCOME_OPERATIONS|POLICY_OPERATIONS
RECOVERY={'before_github_merge':'restore-retained-custody',
          'after_github_merge':'freeze-and-preserve-new-history'}
FIELDS={'schema','request_id','repository','scope','runner','standard','sources',
        'issued_at','expires_at','before','allowed_operations','recovery','sha256'}


def revision(value):
    require(isinstance(value,str) and re.fullmatch('[a-f0-9]{40}',value),
            'Exact source revision is required')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def validate(value, *, now=None):
    now=int(time.time()) if now is None else now
    require(type(now) is int and isinstance(value,dict) and set(value)==FIELDS,
            'Exact protected review-request fields are required')
    payload=copy.deepcopy(value);claimed=payload.pop('sha256')
    require(isinstance(claimed,str) and re.fullmatch('[a-f0-9]{64}',claimed)
            and len(canonical(payload))<=MAX_JSON_BYTES and digest(payload)==claimed,
            'Protected review-request bytes differ from their digest')
    require(type(value['schema']) is int and value['schema']==1
            and isinstance(value['request_id'],str) and re.fullmatch('[a-f0-9]{32}',value['request_id']),
            'Protected review-request identity is unavailable')
    target=value['repository']
    require(isinstance(target,dict) and set(target)=={'name','id','owner_id','ref'}
            and isinstance(target['name'],str) and isinstance(target['ref'],str)
            and isinstance(value['scope'],str)
            and target['name'] in TARGETS and type(target['id']) is int
            and target['id']==TARGETS[target['name']] and target['owner_id']==222414480
            and type(target['owner_id']) is int,'Unadmitted protected repository')
    if target['name'] in FOUNDATIONS:
        require(value['scope'] in {'foundation-qualification','foundation-transition'}
                and target['ref']=='refs/heads/main','Foundation scope must retain actual main')
    else:
        require(value['scope']=='isolated-rehearsal'
                and target['ref']=='refs/heads/authority-rehearsal',
                'Isolated rehearsal cannot mutate accepted helper main custody')
    runner=value['runner'];standard=value['standard']
    require(isinstance(runner,dict) and set(runner)=={'repository','revision','tree'}
            and runner['repository']=='bijux/bijux-iac','Reviewed runner identity is unavailable')
    revision(runner['revision']);revision(runner['tree'])
    require(isinstance(standard,dict) and set(standard)=={'repository','revision'}
            and standard['repository']=='bijux/bijux-std','Owned standard identity is unavailable')
    revision(standard['revision'])
    require(isinstance(value['sources'],dict) and set(value['sources'])==SOURCES,
            'Both foundation source bindings are required')
    for sources in value['sources'].values():
        require(isinstance(sources,dict) and set(sources)=={'github','canonical','personal'},
                'Complete foundation source-provider bindings are required')
        for selected in sources.values():revision(selected)
    require(runner['revision']==value['sources']['bijux/bijux-iac']['github'],
            'Runner must bind the reviewed GitHub source')
    issued,expiry=value['issued_at'],value['expires_at']
    require(type(issued) is int and type(expiry) is int and 0<issued<=now<expiry
            and 0<expiry-issued<=24*60*60,'Protected review request is future-dated, expired or overlong')
    require(isinstance(value['before'],dict) and value['before'],
            'Complete governed before-image is unavailable')
    operations=value['allowed_operations']
    require(isinstance(operations,list) and operations and all(isinstance(op,str) for op in operations)
            and len(operations)==len(set(operations)) and set(operations)<=OPERATIONS,
            'Unknown, empty or duplicated protected operation')
    require(set(operations)<=((FOUNDATION_OPERATIONS if target['name'] in FOUNDATIONS else ISOLATED_OPERATIONS)
                             |OUTCOME_OPERATIONS|(POLICY_OPERATIONS if target['name'] in FOUNDATIONS else set())),
            'Protected operations cannot cross foundation and isolated namespace scopes')
    if 'retire-legacy-admission' in operations:
        require(value['scope']=='foundation-transition',
                'Read-only qualification scope cannot retire the final integration fence')
    if set(operations)&POLICY_OPERATIONS:
        require(operations==['admit-production-proof-policy'] and value['scope']=='foundation-qualification',
                'Proof-policy admission cannot authorize provider mutations')
    require(value['recovery']==RECOVERY,'Both protected recovery boundaries must remain explicit')
    return copy.deepcopy(value)


def seal(payload, *, now=None):
    require(isinstance(payload,dict) and 'sha256' not in payload,'Request is already sealed or invalid')
    return validate({**copy.deepcopy(payload),'sha256':digest(payload)},now=now)


def require_current(value, *, runner, sources, standard, now=None):
    """Inputs come from the independent trusted observer, never request assertions."""
    checked=validate(value,now=now)
    require(checked['runner']==runner and checked['sources']==sources
            and checked['standard']==standard,'Accepted source, runner or standard changed')
    return checked
