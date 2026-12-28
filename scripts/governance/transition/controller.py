"""Join external user decisions, exact before-images and exclusive operation custody."""
from __future__ import annotations
import copy
import time

from scripts.governance.transition import execution,requests,preflight
from scripts.governance.transition.isolated import protocol as isolated_protocol
from scripts.governance.transition.github import admission
from scripts.governance.transition.github import workflows
from scripts.governance.transition.github import native_policy
from scripts.governance.transition.github import validation
from scripts.governance.transition.github import native_fence, events, activation
from scripts.governance.transition.gitlab import custody,runtime
from scripts.governance.transition.journal import RequestStore
from scripts.inventory.authority_governance import RULESETS


def one(rows,identity,*,key='id'):
    admission.require(isinstance(rows,list),'Complete owned resource population required')
    matches=[row for row in rows if isinstance(row,dict) and row.get(key)==identity]
    admission.require(len(matches)==1,'Owned resource is missing or ambiguous')
    return matches[0]


def owned_rules(snapshot):
    name=snapshot['repository'].split('/')[-1]
    admission.require(name in RULESETS,'This route requires a declared foundation')
    selected,history=RULESETS[name]
    return (one(snapshot['github']['rulesets'],selected),
            one(snapshot['github']['rulesets'],history))


def retained_admission(request):
    historical=request['before'].get('retained_custody')
    if historical is None:return owned_rules(request['before'])[0]
    return historical['retained_admission']


def retained_gitlab(request):
    historical=request['before'].get('retained_custody')
    return request['before']['gitlab'] if historical is None else historical['retained_gitlab']


def retained_runtime(request,project_id):
    key=str(project_id);original=request['before']['gitlab'][key]
    if original['project']['builds_access_level']!='disabled':
        return (runtime.retain_environments(project_id,original['project'],original['environments']),
                {'pipelines':original['pipelines'],'schedules':original['schedules']})
    historical=request['before'].get('retained_custody',{}).get('runtime_custody',{}).get(key)
    admission.require(isinstance(historical,dict) and set(historical)=={'retained_environments','drained_queue'},
                      'Observed historical pre-disable custody is required; hidden environments are unavailable')
    return historical['retained_environments'],historical['drained_queue']


def require_legacy_history(request,current):
    historical=request['before'].get('retained_custody')
    repository=request['repository']['name']
    original=request['sources'] if historical is None else historical['source_revisions']
    admission.require(current['sources'][repository]['github']==original[repository]['github'],
                      'GitHub history advanced; freeze native custody and preserve the new commit')


def is_frozen(snapshot):
    selected,history=owned_rules(snapshot)
    admission.image(selected,snapshot['repository']);admission.image(history,snapshot['repository'])
    admission.require(history['bypass_actors']==[]
        and history['rules']==[{'type':'deletion'},{'type':'non_fast_forward'}],
        'Independent history guard differs')
    frozen=selected['bypass_actors']==[] and selected['rules']==[{'type':'update'}]
    if frozen:effective_matches(snapshot,selected)
    return frozen


def require_global_fence(snapshot):
    name=snapshot['repository'].split('/')[-1]
    admission.require(name in RULESETS,'Only declared foundations may stage execution')
    history=one(snapshot['github']['rulesets'],RULESETS[name][1])
    native_policy.history_image(snapshot['repository'],history)
    fences=[row for row in snapshot['github']['rulesets'] if row.get('id')!=history['id']
            and row.get('rules')==[{'type':'update'}] and row.get('bypass_actors')==[]]
    admission.require(fences,'A current zero-bypass global update fence is required')
    for row in fences:
        native_policy.frozen_image(snapshot['repository'],row);effective_matches(snapshot,row)


def effective_matches(snapshot,selected):
    rows=[row for row in snapshot['github']['effective_rules'] if row.get('ruleset_id')==selected['id']]
    admission.require(all(row.get('ruleset_source')==snapshot['repository']
        and row.get('ruleset_source_type')=='Repository' for row in rows),
        'Effective changed rule has another owner')
    projected=[{key:copy.deepcopy(row[key]) for key in ('type','parameters') if key in row} for row in rows]
    admission.require(sorted(projected,key=admission.canonical)==sorted(selected['rules'],key=admission.canonical),
                      'Effective owned admission differs from retained effect')


def expected(request,completed):
    current=copy.deepcopy(request['before']);changed_rules=set()
    for row in completed:
        descriptor=row['descriptor'];after=row['after']
        admission.require(descriptor['repository']==request['repository']['name'],
                          'Historical operation belongs to another repository')
        if descriptor['operation'] in isolated_protocol.OPERATIONS:
            from scripts.governance.transition.isolated import contracts as isolated_contracts
            isolated_contracts.validate(after,current['repository'])
            admission.require(current['isolated']==descriptor['before'],'Historical rehearsal custody changed')
            current['isolated']=copy.deepcopy(after)
            current['github']['rulesets']=copy.deepcopy(after['rulesets'])
            continue
        if descriptor['provider']=='github':
            if descriptor['operation'] in events.OPERATIONS:
                rows=current['github']['action_policies']
                admission.require(rows==descriptor['catalogue'],'Historical Actions policy population changed')
                if descriptor['operation']=='install-validation-event-policy':
                    events.image(after,current['repository'],descriptor['expected'])
                    admission.require(after['id'] not in {row['id'] for row in rows},'New event policy reused an identity')
                    current['github']['action_policies']=events.catalogue([*rows,after],current['repository'])
                else:
                    admission.require(after=={'removed_id':descriptor['removed']['id']},'Event policy removal differs')
                    current['github']['action_policies']=[row for row in rows if row['id']!=descriptor['removed']['id']]
                continue
            if descriptor['operation'] in validation.OPERATIONS:
                operation=descriptor['operation']
                if operation=='enable-validation-workflow':
                    resource=one(current['github']['workflows'],descriptor['workflow_id'])
                    admission.require(resource==descriptor['before']
                        and admission.equivalent(after,descriptor['after']),'Historical native workflow effect changed')
                    resource.clear();resource.update(copy.deepcopy(after))
                else:
                    field='workflow_permissions' if operation=='restrict-validation-permissions' else 'actions'
                    admission.require(current['github'][field]==descriptor['before'] and after==descriptor['after'],
                                      'Historical validation rights or execution effect changed')
                    current['github'][field]=copy.deepcopy(after)
                continue
            if descriptor['operation']==activation.OPERATION:
                identifier=descriptor['before']['id']
                admission.require(one(current['github']['rulesets'],identifier)==descriptor['before']
                    and one(current['github']['rulesets'],descriptor['native']['id'])==descriptor['native']
                    and after==descriptor['after'],'Retained native activation custody differs')
                current['github']['rulesets']=[row for row in current['github']['rulesets'] if row['id']!=identifier]
                current['github']['effective_rules']=[row for row in current['github']['effective_rules']
                                                      if row.get('ruleset_id')!=identifier]
                changed_rules.discard(identifier);continue
            if descriptor['operation']=='install-native-policy':
                native_policy.created_image(current['repository'],after,descriptor['expected'])
                admission.require(not any(row['id']==after['id'] for row in current['github']['rulesets']),
                                  'New native policy reused a retained ruleset identity')
                current['github']['rulesets'].append(copy.deepcopy(after))
                current['github']['rulesets'].sort(key=lambda row:row['id'])
                changed_rules.add(after['id']);continue
            if descriptor['operation']=='remove-prospective-native-policy':
                identifier=descriptor['native']['id']
                admission.require(one(current['github']['rulesets'],identifier)==descriptor['native']
                    and after=={'removed_id':identifier,'remaining_fences':[descriptor['frozen']['id'],descriptor['history']['id']]},
                    'Prospective policy removal differs from retained custody')
                current['github']['rulesets']=[row for row in current['github']['rulesets'] if row['id']!=identifier]
                current['github']['effective_rules']=[row for row in current['github']['effective_rules']
                                                      if row.get('ruleset_id')!=identifier]
                changed_rules.discard(identifier);continue
            kind='workflows' if descriptor['operation']=='quarantine-workflows' else 'rulesets'
            resource=one(current['github'][kind],descriptor['before']['id'])
            admission.require(admission.equivalent(resource,descriptor['before'])
                and admission.equivalent(after,descriptor['after']),
                'Historical admission effect differs from retained custody')
            resource.clear();resource.update(copy.deepcopy(after))
            if kind=='rulesets':changed_rules.add(after['id'])
        else:
            project=current['gitlab'][str(descriptor['project_id'])]
            operation=descriptor['operation']
            if operation in {'fence-ci-runtime','restore-ci-runtime'}:
                admission.require(project['project']==descriptor['before']
                    and after==descriptor['after'],'Historical runtime effect changed')
                project['project']=copy.deepcopy(after)
                if operation=='fence-ci-runtime':
                    project.pop('environments');project.pop('pipelines');project.pop('schedules')
                    project['execution']={'status':'runtime-disabled','environment':'unavailable',
                                          'queues':'unavailable','schedules':'unavailable'}
                else:
                    project.pop('execution')
                    project.update(environments=copy.deepcopy(descriptor['retained']['environments']),
                        pipelines=copy.deepcopy(descriptor['restored_queue']['pipelines']),
                        schedules=copy.deepcopy(descriptor['restored_queue']['schedules']))
            else:
                admission.require(operation in {'freeze','restore'},'Historical runtime recovery requires its owning factory')
                spec=custody.PROJECTS[descriptor['project_id']]
                resource=one(project['branches'],'main',key='name') if spec['kind']=='canonical' else one(project['deploy_keys'],spec['key'])
                admission.require(resource==descriptor['before'] and after==descriptor['after'],
                                  'Historical GitLab effect changed')
                resource.clear();resource.update(copy.deepcopy(after))
    return current,changed_rules


def compare(current,retained,changed_rules):
    actual=copy.deepcopy(current);wanted=copy.deepcopy(retained)
    # GitHub's effective-rule response annotates rules with their source. A
    # completed owned ruleset replacement changes only that source's rows.
    # Verify its complete new rule body and retain all other effective rules.
    for identifier in changed_rules:
        selected=one(wanted['github']['rulesets'],identifier)
        effective_matches(actual,selected)
        for value in (actual,wanted):
            value['github']['effective_rules']=[row for row in value['github']['effective_rules']
                                               if row.get('ruleset_id')!=identifier]
    admission.require(admission.canonical(actual)==admission.canonical(wanted),
                      'Fresh complete before-image differs from reviewed custody')


def proposal(request,current,operation,*,project_id=None,workflow_id=None,completed=None,qualification=None):
    admission.require(operation in request['allowed_operations'],'Operation is outside reviewed scope')
    repository=request['repository']['name']
    if operation in isolated_protocol.OPERATIONS:
        admission.require(project_id is None and workflow_id is None and request['scope']=='isolated-rehearsal'
            and repository not in requests.FOUNDATIONS,'Only the exact isolated branch may use rehearsal operations')
        from scripts.governance.transition import rehearsal
        return rehearsal.proposal(request,current,operation,completed or [])
    admission.require(repository in requests.FOUNDATIONS,'Foundation route cannot select an isolated fixture')
    if operation==activation.OPERATION:
        admission.require(project_id is None and workflow_id is None
            and request['scope']=='foundation-transition','Native activation requires its exact transition scope')
        require_global_fence(current);require_gitlab_fenced(request,current,runtime_closed=True)
        from scripts.governance.transition.qualification.verification import Capability
        admission.require(isinstance(qualification,Capability)
            and qualification.summary()==request['before'].get('native_qualification'),
            'Fresh production proof cannot be replaced by saved candidate flags')
        admission.require(current['github']['actions'].get('enabled') is True
            and current['github']['workflow_permissions']==validation.RIGHTS,
            'Qualified read-only native execution must precede legacy retirement')
        validation.state(repository,validation_state(current))
        retained=request['before'].get('retained_custody',{}).get('native_policy')
        admission.require(isinstance(retained,dict) and type(retained.get('id')) is int,
            'Positively retained native creation identity is required')
        selected,history=owned_rules(current);native=one(current['github']['rulesets'],retained['id'])
        admission.require(native==retained,'Current native policy differs from authentic retained creation custody')
        effective_matches(current,selected);effective_matches(current,native);effective_matches(current,history)
        return activation.plan(repository,request['repository']['id'],current['sources'][repository]['github'],
            retained_admission(request),selected,history,native,current['github']['rulesets'],qualification=qualification)
    if operation=='freeze-native-policy':
        admission.require(project_id is None and workflow_id is None,'Native freeze cannot select another provider target')
        retained=request['before'].get('retained_custody',{}).get('native_policy')
        admission.require(isinstance(retained,dict) and type(retained.get('id')) is int,
                          'Positively observed historical native policy identity is required')
        current_native=one(current['github']['rulesets'],retained['id'])
        history=one(current['github']['rulesets'],RULESETS[repository.removeprefix('bijux/')][1])
        return native_fence.plan(repository,request['repository']['id'],current['sources'][repository]['github'],
            current_native,history,current['github']['rulesets'],retained_native_id=retained['id'],
            retired_legacy_id=retained_admission(request)['id'])
    if operation in events.OPERATIONS:
        admission.require(project_id is None and workflow_id is None,'Event policy cannot select another target')
        require_global_fence(current);require_gitlab_fenced(request,current,runtime_closed=True)
        admission.require(current['github']['actions'].get('enabled') is False
            and 'validation_source' in current,'Event policy requires disabled execution and inspected source')
        rows=current['github']['action_policies'];removed=None
        if operation=='remove-validation-event-policy':
            selected=[row for row in events.catalogue(rows,repository) if row.get('name')==events.NAME]
            admission.require(len(selected)==1,'Exact retained review event policy required');removed=selected[0]
        return events.plan(repository,request['repository']['id'],current['sources'][repository]['github'],rows,remove=removed)
    if operation in validation.OPERATIONS:
        admission.require(project_id is None,'Native validation cannot select a GitLab project')
        require_global_fence(current)
        if operation!='disable-validation-execution':require_gitlab_fenced(request,current,runtime_closed=True)
        if operation=='enable-read-only-validation':
            policies=events.catalogue(current['github'].get('action_policies'),repository)
            review=[row for row in policies if row.get('name')==events.NAME]
            admission.require(len(review)==1,'Exact source-owned review event policy is required before execution')
            events.image(review[0],repository,events.body(repository))
        state={key:current['github'][key] for key in ('actions','workflow_permissions','workflows')}
        admission.require('validation_source' in current,'Independent workflow source inspection required')
        state['validation_source']=current['validation_source']
        return validation.plan(repository,request['repository']['id'],state,operation,workflow_id=workflow_id)
    selected,history=owned_rules(current)
    if operation in {'install-native-policy','remove-prospective-native-policy'}:
        admission.require(project_id is None and workflow_id is None and is_frozen(current)
            and current['github']['actions'].get('enabled') is False,
            'Prospective native policy requires the surviving update and execution fences')
        require_gitlab_fenced(request,current,runtime_closed=True)
        original=retained_admission(request)
        native=None
        if operation=='remove-prospective-native-policy':
            rows=[row for row in current['github']['rulesets'] if row.get('name')==native_policy.NAME]
            admission.require(len(rows)==1,'Exact prospective native policy required')
            native=rows[0]
        planned=native_policy.plan(repository,request['repository']['id'],current['sources'][repository]['github'],
            original,selected,history,current['github']['rulesets'],remove=native)
        admission.require(planned['declared']['standard']==request['standard']['revision'],
                          'Native policy source contract differs from reviewed standard')
        return planned
    if operation=='quarantine-workflows':
        admission.require(project_id is None and is_frozen(current)
                and current['github']['actions'].get('enabled') is False,
                'Quarantine requires the global zero-bypass admission and execution fences')
        return workflows.plan(repository,request['repository']['id'],current['sources'][repository]['github'],
                              current['github']['workflows'],workflow_id)
    admission.require(workflow_id is None,'This operation cannot select a workflow')
    if operation in {'freeze-admission','restore-admission'}:
        admission.require(project_id is None,'GitHub admission cannot alias a GitLab project')
        original=retained_admission(request)
        if operation=='restore-admission':
            require_legacy_history(request,current)
            admission.require(current['github']['actions'].get('enabled') is False,
                              'Legacy writer recovery requires GitHub execution disabled')
            for key,retained in retained_gitlab(request).items():
                admission.require(current['gitlab'][key]==retained,
                                  'Legacy admission recovery requires exact GitLab custody restored')
        return admission.plan(repository,request['repository']['id'],selected,history,
                              restore=original if operation=='restore-admission' else None)
    admission.require(is_frozen(current),'GitLab custody requires the zero-bypass global GitHub fence')
    admission.require(type(project_id) is int and project_id in custody.PROJECTS
            and custody.PROJECTS[project_id]['repository']==repository,
            'GitLab operation belongs to another foundation')
    project=current['gitlab'][str(project_id)];original=retained_gitlab(request)[str(project_id)]
    spec=custody.PROJECTS[project_id]
    if operation in {'freeze-gitlab-writers','restore-gitlab-writers'}:
        recovering=operation=='restore-gitlab-writers'
        if recovering:require_legacy_history(request,current)
        admission.require(not recovering or current['github']['actions'].get('enabled') is False,
                          'GitLab writer recovery requires GitHub execution disabled')
        branch=one(project['branches'],'main',key='name')
        before=branch if spec['kind']=='canonical' else one(project['deploy_keys'],spec['key'])
        restore=(one(original['branches'],'main',key='name') if spec['kind']=='canonical'
                 else one(original['deploy_keys'],spec['key'])) if recovering else None
        return custody.plan(project_id,before,protected_branch=None if spec['kind']=='canonical' else branch,
                            restore=restore)
    admission.require(operation in {'fence-ci-runtime','restore-ci-runtime'},
                      'Operation requires its separately qualified owning factory')
    require_gitlab_fenced(request,current)
    if operation=='restore-ci-runtime':
        require_legacy_history(request,current)
        admission.require(current['github']['actions'].get('enabled') is False,
                          'Runtime recovery requires GitHub execution disabled')
        retained,queue=retained_runtime(request,project_id)
        return runtime.plan(project_id,project['project'],restore=retained,restored_queue=queue)
    return runtime.plan(project_id,project['project'],environments=project.get('environments'),
                        queue={'pipelines':project.get('pipelines'),'schedules':project.get('schedules')})


def require_gitlab_fenced(request,current,*,runtime_closed=False):
    for key,value in current['gitlab'].items():
        declared=custody.PROJECTS[int(key)]
        branch=one(value['branches'],'main',key='name')
        custody.branch_image(branch,declared,0)
        if declared['kind']=='personal':custody.key_image(one(value['deploy_keys'],declared['key']),declared,False)
        if runtime_closed:
            retained=retained_runtime(request,int(key))[0] if declared['kind']=='canonical' else None
            runtime.closed_custody(int(key),value['project'],retained=retained)


def apply(request,operation,*,store,ledger,broker,observe,runner,standard,project_id=None,
          workflow_id=None,observe_runtime=None,observe_workflows=None,observe_rulesets=None,
          observe_validation=None,observe_isolated=None,observe_event_policies=None,qualification=None,clock=time.time):
    """The trusted operator supplies real decision custody; no request can approve itself."""
    now=int(clock());request=requests.validate(request,now=now)
    admission.require(broker.write_enabled is False,'Operator broker must enter read-only')
    journal=RequestStore(store,request,now=now)
    completed=journal.completed();retained,changed=expected(request,completed)
    current=observe();compare(current,retained,changed)
    if operation==activation.OPERATION:
        admission.require(qualification is not None
            and qualification.bind_fresh(current)==request['before'].get('native_qualification'),
            'Initial production policy does not bind the actual fresh complete source/operator frame')
    admission.require(current['operator_transport']==preflight.broker_view(broker),
                      'Actual broker executable identity differs from reviewed custody')
    requests.require_current(request,runner=runner(),sources=current['sources'],standard=standard(),now=int(clock()))
    decision=ledger.verify(request,operator=current['operator'],now=int(clock()))
    journal.retain_admission(decision)
    planned=proposal(request,current,operation,project_id=project_id,workflow_id=workflow_id,completed=completed,qualification=qualification)
    def admitted(value):
        admission.require(value==planned,'Operation changed during admission')
        # This is consent to claim durable custody, never the write boundary.
        # The complete provider census is refreshed after broker latency below.
        admission.require(request['runner']==runner() and request['standard']==standard(),
                          'Reviewed local runner or standard changed')
        admission.require(ledger.verify(request,operator=current['operator'],now=int(clock()))==decision,
                          'External user decision changed')
        return True

    def write(provider,method,path,body):
        admission.require(getattr(broker,'mutation_guard',None) is None,'Unexpected existing mutation guard')
        def final_decision():
            # The broker calls this after its authenticated identity, target
            # and configuration reads, so their latency cannot outlive consent.
            if operation==activation.OPERATION:
                admission.require(qualification.fresh()==request['before']['native_qualification'],
                    'Final current production qualification changed')
            fresh=observe();compare(fresh,retained,changed)
            if operation==activation.OPERATION:
                admission.require(qualification.bind_fresh(fresh)==request['before']['native_qualification'],
                    'Final external production policy does not bind fresh sources/operator after proof latency')
            admission.require(fresh['operator_transport']==preflight.broker_view(broker),
                              'Actual broker executable identity changed')
            selected_runner=runner();selected_standard=standard()
            latest=int(clock())
            requests.require_current(request,runner=selected_runner,sources=fresh['sources'],
                                     standard=selected_standard,now=latest)
            admission.require(ledger.verify(request,operator=fresh['operator'],now=latest)==decision,
                              'Final external user decision changed or expired')
            return True
        broker.mutation_guard=final_decision
        broker.write_enabled=True
        try:return broker.write(provider,method,path,body)
        finally:
            broker.write_enabled=False;broker.mutation_guard=None
    result=execution.execute(journal,planned,read=broker.read,write=write,admit=admitted,qualification=qualification,
        observe_runtime=observe_runtime,observe_workflows=observe_workflows,
        observe_rulesets=observe_rulesets or (lambda repository:observe()['github']['rulesets']),
        observe_validation=observe_validation or (lambda repository:validation_state(observe())),
        observe_event_policies=observe_event_policies or (lambda repository:observe()['github']['action_policies']),
        observe_isolated=observe_isolated or (lambda repository:observe()['isolated']))
    return {'request_sha256':request['sha256'],'operation_sha256':planned['sha256'],
            'operation':operation,'decision':decision,'after':result,'remote_writes':True}


def validation_state(snapshot):
    return {**{key:snapshot['github'][key] for key in ('actions','workflow_permissions','workflows')},
            'validation_source':snapshot['validation_source']}
