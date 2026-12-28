"""Execute a source-bound atomic operation using externally admitted host custody."""
from __future__ import annotations
import argparse
import copy
import json
from pathlib import Path
import subprocess
import time

from scripts.governance.transition import cli,controller,preflight,requests
from scripts.governance.transition.isolated import protocol as isolated_protocol
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.decisions import DecisionLedger
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.gitlab import runtime
from scripts.governance.transition.observations import operator_census
from scripts.governance.transition.providers import Broker,TransportError,InvocationBudget
from scripts.governance.transition.github import validation_source
from scripts.inventory.repositories import ROOT

SUPPORTED={'freeze-admission','restore-admission','freeze-gitlab-writers',
           'restore-gitlab-writers','fence-ci-runtime','restore-ci-runtime','quarantine-workflows',
           'install-native-policy','remove-prospective-native-policy'}
SUPPORTED|={'restrict-validation-permissions','enable-validation-workflow',
            'enable-read-only-validation','disable-validation-execution','freeze-native-policy','retire-legacy-admission',
            'install-validation-event-policy','remove-validation-event-policy'}

SUPPORTED |= isolated_protocol.OPERATIONS
SUPPORTED |= requests.OUTCOME_OPERATIONS|requests.POLICY_OPERATIONS


def observers(broker,request,operator_root,*,source_parser=None):
    repository=request['repository']['name'];prefix='repos/'+repository;source_cache=None
    source_requested='validation_source' in request['before']
    parser_sha=request['before'].get('validation_source',{}).get('parser_policy_sha256')
    require((parser_sha is None)==(source_parser is None)
        and (source_parser is None or source_parser.sha256==parser_sha),
        'Source inspection requires its exact independently admitted parser')
    disable_only=request['before'].get('validation_source',{}).get('status')=='not-required-for-execution-disable'
    def inspected(current):
        nonlocal source_cache
        if disable_only:return {'status':'not-required-for-execution-disable'}
        if source_cache is None:
            if source_parser is None:source_cache=validation_source.observe(repository,current)
            else:
                source_cache=validation_source.observe(repository,current,parser=source_parser)
                source_cache['parser_policy_sha256']=source_parser.sha256
        require(source_cache['revision']==current,'Accepted validation source advanced during the operation')
        return copy.deepcopy(source_cache)
    def current():
        # Compare one complete fresh census to the independently repeated
        # reviewed before-image. Immutable workflow bytes may be reused only
        # while the freshly observed main revision remains identical.
        value=preflight.capture(operator_census(broker),repository)
        if source_parser is not None:source_parser.bind(value)
        if source_requested:value['validation_source']=inspected(value['sources'][repository]['github'])
        if repository not in requests.FOUNDATIONS:
            from scripts.governance.transition.isolated.observation import capture as isolated
            value['isolated']=isolated(operator_census(broker),repository)
        historical=request['before'].get('retained_custody')
        if historical is not None:
            from scripts.governance.transition.recovery_custody import observe as retained
            if repository not in requests.FOUNDATIONS:
                from scripts.governance.transition.rehearsal import retained
            value['retained_custody']=retained(operator_root,historical['source_request_sha256'],
                                              repository,operator=value['operator'])
        if source_parser is not None:source_parser.bind(value)
        return value
    def rulesets(selected):
        require(selected==repository,'Ruleset observer cannot change repository')
        reader=operator_census(broker)
        rows=reader.pages('github',prefix+'/rulesets?includes_parents=true')
        require(all(row.get('source_type')=='Repository' and row.get('source')==repository for row in rows),
                'Inherited rules require independent source custody')
        return [reader.read('github',prefix+'/rulesets/'+str(row['id'])) for row in rows]
    def staging(selected):
        require(selected==repository and source_requested,'Owned validation source required')
        reader=operator_census(broker)
        revision=reader.read('github',prefix+'/git/ref/heads/main')['object']['sha']
        return {'actions':reader.read('github',prefix+'/actions/permissions'),
                'workflow_permissions':reader.read('github',prefix+'/actions/permissions/workflow'),
                'workflows':reader.pages('github',prefix+'/actions/workflows',member='workflows'),
                'validation_source':inspected(revision)}
    return current,rulesets,staging


def execution_observers(broker,request,operator_root,*,source_parser=None):
    """Keep complete admission reads separate from repeated owned-resource reads."""
    current,rulesets,staging=observers(broker,request,operator_root,source_parser=source_parser)
    repository=request['repository']['name']
    def isolated(selected):
        require(selected==repository and selected not in requests.FOUNDATIONS,
                'Isolated resource observer cannot change namespace')
        from scripts.governance.transition.isolated.observation import capture
        return capture(operator_census(broker),selected)
    def event_policies(selected):
        require(selected==repository,'Event-policy observer cannot change namespace')
        from scripts.governance.transition.github.events import observe
        return observe(operator_census(broker),selected)
    def workflows(selected):
        require(selected==repository,'Workflow observer cannot change namespace')
        return operator_census(broker).pages('github','repos/'+selected+'/actions/workflows',member='workflows')
    def project_runtime(identifier):
        require(type(identifier) is int and identifier in runtime.PROJECTS
                and runtime.PROJECTS[identifier]['repository']==repository,
                'Runtime observer cannot change governed project')
        return runtime.observe(operator_census(broker),identifier)
    return {'observe':current,'observe_rulesets':rulesets,'observe_validation':staging,
        'observe_runtime':project_runtime,'observe_workflows':workflows,
        'observe_isolated':isolated,'observe_event_policies':event_policies}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_subparsers(dest='action',required=True)
    apply=actions.add_parser('apply',help='require an authentic external decision and fresh complete before-image')
    apply.add_argument('--request',required=True,type=Path)
    apply.add_argument('--operation',required=True,choices=sorted(SUPPORTED-requests.OUTCOME_OPERATIONS-requests.POLICY_OPERATIONS))
    apply.add_argument('--project-id',type=int)
    apply.add_argument('--workflow-id',type=int)
    apply.add_argument('--operator-root',required=True,type=Path)
    apply.add_argument('--broker-pins',required=True,type=Path)
    apply.add_argument('--output',required=True,type=Path)
    apply.add_argument('--production-runs',type=Path)
    apply.add_argument('--trusted-root',type=Path)
    args=parser.parse_args(argv)
    budget=None
    try:
        packet=cli.ordinary_json(args.request)
        require(isinstance(packet,dict) and set(packet)=={'request','census','transport','application_ready','external_decision_required'}
                and packet['application_ready'] is False and packet['external_decision_required'] is True,
                'Exact nonaccepting review packet required')
        request=requests.validate(packet['request'],now=int(time.time()));root=args.operator_root.absolute()
        require(root.resolve()==root and not root.is_relative_to(ROOT.resolve()),
                'Operator custody must be ordinary and outside candidate checkout')
        budget=InvocationBudget()
        broker=Broker(cli.ordinary_json(args.broker_pins),write_enabled=False,execute=budget)
        def standard():
            path=ROOT/'.github/standards/bijux-std.sha'
            require(path.resolve()==path and path.is_file(),'Ordinary accepted standard pin required')
            return {'repository':'bijux/bijux-std','revision':path.read_text().strip()}
        with IntentStore(root),IntentStore(root/'intents') as store,DecisionLedger(root/'decisions') as ledger:
            qualification=None;source_parser=None
            if args.operation=='retire-legacy-admission':
                require(args.production_runs is not None and args.trusted_root is not None,
                    'Actual production PR and existing-main families must be reverified before activation')
                from scripts.governance.transition.qualification import session
                qualification=session.collect(root,request['repository']['name'],ledger=ledger,broker=broker,
                    runs=cli.ordinary_json(args.production_runs),trusted_root=args.trusted_root,clock=time.time)
                source_parser=qualification.source_parser()
            elif request['before'].get('validation_source',{}).get('parser_policy_sha256') is not None:
                from scripts.governance.transition.qualification import session
                source_parser=session.source_parser(root,request['repository']['name'],ledger=ledger,broker=broker,clock=time.time)
            observed=execution_observers(broker,request,args.operator_root,source_parser=source_parser)
            if qualification is not None:
                original=observed['observe']
                def with_proof():return {**original(),'native_qualification':qualification.summary()}
                observed['observe']=with_proof
            if args.operation!='retire-legacy-admission':
                require(args.production_runs is None and args.trusted_root is None,
                    'Recovery and other operations cannot borrow or require an old proof policy')
            result=controller.apply(request,args.operation,store=store,ledger=ledger,broker=broker,
                **observed,
                runner=cli.runner,standard=standard,project_id=args.project_id,workflow_id=args.workflow_id,qualification=qualification)
        cli.retain_output(args.output,{**result,'transport':budget.observation()})
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        value={'status':'unavailable','error_type':type(error).__name__,
               'mutation_disposition':'unconfirmed; inspect retained operator custody'}
        if isinstance(error,TransportError):value.update(provider=error.provider,http_status=error.status)
        if budget is not None:value['transport']=budget.observation()
        print(json.dumps(value,sort_keys=True));return 1
    print(json.dumps({'status':'verified-operation','operation':args.operation,
                      'request_sha256':result['request_sha256'],'remote_writes':True},sort_keys=True))
    return 0


if __name__=='__main__':raise SystemExit(main())
