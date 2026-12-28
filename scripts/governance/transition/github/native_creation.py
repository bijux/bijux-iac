"""Verify a unique current native-policy effect without asserting historical causation."""
from __future__ import annotations

import copy

from scripts.governance.transition import requests
from scripts.governance.transition.github import native_policy
from scripts.governance.transition.github.admission import canonical,require
from scripts.governance.transition.isolated import contracts,policy,protocol

OPERATIONS={'install-native-policy','install-rehearsal-native'}


def effect(custody,current,*,sources):
    """The caller must separately authenticate custody, fresh observations and new consent."""
    from scripts.governance.transition.controller import compare,expected
    require(isinstance(custody,dict) and custody.get('status')=='unresolved'
            and custody.get('application_ready') is False and custody.get('retry_allowed') is False,
            'Authenticated unresolved custody is required')
    sealed=copy.deepcopy(custody);claimed=sealed.pop('sha256',None)
    require(claimed==requests.digest(sealed),'Unresolved custody digest differs')
    operation=custody['operation'];repository=custody['repository']
    value=copy.deepcopy(operation);digest=value.pop('sha256',None)
    require(digest==requests.digest(value) and operation.get('operation') in OPERATIONS
            and operation.get('provider')=='github' and operation.get('method')=='POST'
            and operation.get('endpoint')=='repos/'+repository+'/rulesets',
            'Only an uncertain native-policy creation may be reconciled')
    require(isinstance(sources,dict) and set(sources)==requests.SOURCES,
            'Fresh admitted foundation source bindings are required')
    for row in sources.values():
        require(isinstance(row,dict) and set(row)=={'github','canonical','personal'},
                'Complete fresh source providers are required')
        for revision in row.values():requests.revision(revision)
    require(current.get('repository')==repository and current.get('sources')==sources,
            'Fresh observation belongs to another namespace or source binding')
    before,changed_rules=expected(custody['request'],custody['completed_prefix'])
    require(before['repository']==repository,'Original request belongs to another repository')
    if operation['operation']=='install-rehearsal-native':
        require(protocol.plan(repository,operation['before'],'install-rehearsal-native')==operation
                and before['isolated']==operation['before'],
                'Uncertain fixture creation differs from its owned before-image')
        observed=contracts.validate(current['isolated'],repository);policy.effective(observed)
        previous={row['id'] for row in operation['before']['rulesets']}
        added=[row for row in observed['rulesets'] if row['id'] not in previous]
        require(len(added)==1,'Current native creation is missing or ambiguous')
        resource=added[0];policy.image(resource,repository,'native')
        wanted=copy.deepcopy(operation['before'])
        wanted['rulesets']=contracts.catalogue([*wanted['rulesets'],resource])
        wanted['effective_rules']=copy.deepcopy(observed['effective_rules'])
        require(canonical(wanted)==canonical(observed),
                'Current creation changed another rule, main, branch, settings or workflow')
        before['isolated']=copy.deepcopy(observed)
        before['github']['rulesets']=copy.deepcopy(observed['rulesets'])
        after=copy.deepcopy(observed)
    else:
        require(repository in requests.FOUNDATIONS
                and sources[repository]==before['sources'][repository],
                'Foundation creation cannot cross its source-provider history')
        regenerated=native_policy.plan(repository,operation['repository_id'],operation['source_revision'],
            operation['retained'],operation['frozen'],operation['history'],operation['catalogue'])
        require(regenerated==operation and before['github']['rulesets']==operation['catalogue'],
                'Uncertain foundation creation differs from its owned complete catalogue')
        observed=native_policy.population(current['github']['rulesets'])
        previous={row['id'] for row in operation['catalogue']}
        added=[row for row in observed if row['id'] not in previous]
        require(len(added)==1,'Current native creation is missing or ambiguous')
        resource=added[0];native_policy.created_image(repository,resource,operation['expected'])
        require(observed==native_policy.population([*operation['catalogue'],resource]),
                'Another retained foundation ruleset changed')
        before['github']['rulesets']=observed
        changed_rules.add(resource['id'])
        after=copy.deepcopy(resource)
    # Other foundation sources may advance during an isolated hold. Their exact
    # current values belong to the new decision; the protected target remains fixed.
    before['sources']=copy.deepcopy(sources)
    compare(current,before,changed_rules)
    return {'operation_sha256':operation['sha256'],'resource':copy.deepcopy(resource),'after':after,
            'claim':'observed current effect; historical causation is not established',
            'retry_allowed':False,'writer_grants':False}
