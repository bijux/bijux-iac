"""Stage only accepted read-only roots behind independent zero-writer fences."""
from __future__ import annotations
import copy
import re

from scripts.governance.transition.github.admission import TARGETS,canonical,equivalent,require
from scripts.governance.transition.github.workflows import catalogue
from scripts.governance.transition.github.native_policy import contract
from scripts.governance.transition.requests import digest,revision

RIGHTS={'default_workflow_permissions':'read','can_approve_pull_request_reviews':False}
OPERATIONS={'restrict-validation-permissions','enable-validation-workflow',
            'enable-read-only-validation','disable-validation-execution'}


def state(repository,value,*,inspect_source=True):
    require(isinstance(value,dict) and set(value)=={'actions','workflow_permissions','workflows','validation_source'},
            'Complete validation staging state required')
    actions=value['actions'];rights=value['workflow_permissions'];source=value['validation_source']
    require(isinstance(actions,dict) and type(actions.get('enabled')) is bool
            and isinstance(rights,dict) and set(rights)==set(RIGHTS)
            and rights['default_workflow_permissions'] in {'read','write'}
            and type(rights['can_approve_pull_request_reviews']) is bool,
            'Actual execution and token permission state required')
    catalogue(value['workflows'])
    if not inspect_source:return copy.deepcopy(value)
    declared=contract(repository)
    require(isinstance(source,dict) and type(source.get('schema')) is int and source['schema']==1 and source.get('repository')==repository
            and source.get('standard')==declared['standard']
            and source.get('contract_sha256')==declared['contract_sha256']
            and isinstance(source.get('files'),dict) and source['files'],
            'Independently inspected accepted workflow source required')
    revision(source.get('revision'))
    owned=declared['declaration']
    allowed={row['path'] for row in owned['workflows'].values()}|{
        row['callee'] for row in owned['producer_bindings']['roles'].values()}
    require({path for path,row in source['files'].items() if isinstance(row,dict)
             and row.get('execution')=='validation-only'}==allowed
            and all(isinstance(row,dict) and row.get('execution') in {'validation-only','quarantined'}
                and isinstance(row.get('sha256'),str) and re.fullmatch('[a-f0-9]{64}',row['sha256'])
                for row in source['files'].values()),
            'Workflow execution scope differs from the accepted owner contract')
    return copy.deepcopy(value)


def plan(repository,repository_id,current,operation,*,workflow_id=None):
    require(repository in TARGETS and type(repository_id) is int and TARGETS[repository]==repository_id
            and operation in OPERATIONS,'Unadmitted validation staging operation')
    current=state(repository,current,inspect_source=operation!='disable-validation-execution');prefix='repos/'+repository
    require(operation=='disable-validation-execution' or current['actions']['enabled'] is False,
            'Workflow and token staging must precede execution enablement')
    if operation=='enable-validation-workflow':
        require(current['workflow_permissions']==RIGHTS,'Native job tokens must already default to read-only')
        rows=[row for row in current['workflows'] if row['id']==workflow_id]
        require(type(workflow_id) is int and len(rows)==1 and rows[0]['state'] in {
            'disabled_manually','disabled_inactivity','disabled_fork'},'Retained disabled workflow required')
        before=rows[0];source=current['validation_source']['files'].get(before['path'])
        require(isinstance(source,dict) and source.get('execution')=='validation-only',
                'Quarantined or uninspected workflow cannot acquire execution')
        after={**copy.deepcopy(before),'state':'active'}
        endpoint=prefix+'/actions/workflows/'+str(workflow_id)+'/enable';body={}
        resource=prefix+'/actions/workflows/'+str(workflow_id)
    elif operation=='restrict-validation-permissions':
        require(workflow_id is None and current['workflow_permissions']!=RIGHTS,
                'Only an actual token-rights narrowing may be requested')
        before=current['workflow_permissions'];after=copy.deepcopy(RIGHTS)
        endpoint=resource=prefix+'/actions/permissions/workflow';body=copy.deepcopy(RIGHTS)
    else:
        require(workflow_id is None,'Execution activation cannot select a workflow')
        enable=operation=='enable-read-only-validation'
        require(current['actions']['enabled'] is not enable,'Execution already has the selected state')
        if enable:
            require(current['workflow_permissions']==RIGHTS,'Validation cannot enable write-default job tokens')
            allowed={path for path,row in current['validation_source']['files'].items()
                     if row.get('execution')=='validation-only'}
            actual={row['path']:row['state'] for row in current['workflows']}
            require(allowed and allowed<=set(actual)
                    and all(actual[path]=='active' for path in allowed)
                    and all(row['state']!='active' for row in current['workflows'] if row['path'] not in allowed),
                    'Every owned native root/callee must be staged and every other workflow quarantined')
        before=current['actions'];after={**copy.deepcopy(before),'enabled':enable}
        endpoint=resource=prefix+'/actions/permissions';body={'enabled':enable}
    value={'provider':'github','operation':operation,'repository':repository,'repository_id':repository_id,
           'current':current,'workflow_id':workflow_id,'before':copy.deepcopy(before),'after':after,
           'method':'PUT','endpoint':endpoint,'resource':resource,'body':body}
    return {**value,'sha256':digest(value)}


def execute(proposal,*,read,write,observe_current,admit,claim,retain):
    require(callable(observe_current),'Independent source and execution staging observer required')
    value=copy.deepcopy(proposal);claimed=value.pop('sha256',None)
    require(claimed==digest(value) and plan(value['repository'],value['repository_id'],
            value['current'],value['operation'],workflow_id=value['workflow_id'])==proposal,
            'Validation descriptor differs from the accepted owning source')
    def unchanged():
        fresh=state(value['repository'],observe_current(value['repository']),
                    inspect_source=value['operation']!='disable-validation-execution')
        require(canonical(fresh)==canonical(value['current']),
                'Actual workflow source, complete catalogue or token/execution state changed')
    unchanged();require(admit(copy.deepcopy(proposal)) is True,'Independent operator admission unavailable')
    unchanged();require(claim(copy.deepcopy(proposal)) is True,'Durable exclusive staging intent unavailable')
    retain({'state':'intent','descriptor':copy.deepcopy(proposal)})
    try:
        write('PUT',value['endpoint'],copy.deepcopy(value['body']))
        actual=read(value['resource'])
        require(equivalent(actual,value['after']),'Complete owned staging readback differs')
        expected=copy.deepcopy(value['current'])
        if value['operation']=='enable-validation-workflow':
            expected['workflows']=[copy.deepcopy(actual) if row['id']==actual['id'] else row
                                   for row in expected['workflows']]
        elif value['operation']=='restrict-validation-permissions':expected['workflow_permissions']=actual
        else:expected['actions']=actual
        require(canonical(state(value['repository'],observe_current(value['repository']),
            inspect_source=value['operation']!='disable-validation-execution'))==canonical(expected),
                'Validation staging changed another workflow, source or permission')
    except BaseException:
        retain({'state':'unknown','sha256':claimed,'retry_allowed':False});raise
    retain({'state':'observed','sha256':claimed,'after':copy.deepcopy(actual)})
    return actual
