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
from scripts.governance.transition.observations import Census
from scripts.governance.transition.providers import Broker,TransportError,InvocationBudget
from scripts.governance.transition.github import validation_source
from scripts.inventory.repositories import ROOT

SUPPORTED={'freeze-admission','restore-admission','freeze-gitlab-writers',
           'restore-gitlab-writers','fence-ci-runtime','restore-ci-runtime','quarantine-workflows',
           'install-native-policy','remove-prospective-native-policy'}
SUPPORTED|={'restrict-validation-permissions','enable-validation-workflow',
            'enable-read-only-validation','disable-validation-execution','freeze-native-policy',
            'install-validation-event-policy','remove-validation-event-policy'}

SUPPORTED |= isolated_protocol.OPERATIONS


def observers(broker,request,operator_root):
    repository=request['repository']['name'];prefix='repos/'+repository;source_cache=None
    source_requested='validation_source' in request['before']
    disable_only=request['before'].get('validation_source',{}).get('status')=='not-required-for-execution-disable'
    def inspected(current):
        nonlocal source_cache
        if disable_only:return {'status':'not-required-for-execution-disable'}
        if source_cache is None:
            source_cache=validation_source.observe(repository,current)
        require(source_cache['revision']==current,'Accepted validation source advanced during the operation')
        return copy.deepcopy(source_cache)
    def current():
        # Compare one complete fresh census to the independently repeated
        # reviewed before-image. Immutable workflow bytes may be reused only
        # while the freshly observed main revision remains identical.
        value=preflight.capture(Census(broker),repository)
        if source_requested:value['validation_source']=inspected(value['sources'][repository]['github'])
        if repository not in requests.FOUNDATIONS:
            from scripts.governance.transition.isolated.observation import observe as isolated
            value['isolated']=isolated(Census(broker),repository)
        historical=request['before'].get('retained_custody')
        if historical is not None:
            from scripts.governance.transition.recovery_custody import observe as retained
            if repository not in requests.FOUNDATIONS:
                from scripts.governance.transition.rehearsal import retained
            value['retained_custody']=retained(operator_root,historical['source_request_sha256'],
                                              repository,operator=value['operator'])
        return value
    def rulesets(selected):
        require(selected==repository,'Ruleset observer cannot change repository')
        reader=Census(broker)
        rows=reader.pages('github',prefix+'/rulesets?includes_parents=true')
        require(all(row.get('source_type')=='Repository' and row.get('source')==repository for row in rows),
                'Inherited rules require independent source custody')
        return [reader.read('github',prefix+'/rulesets/'+str(row['id'])) for row in rows]
    def staging(selected):
        require(selected==repository and source_requested,'Owned validation source required')
        reader=Census(broker)
        revision=reader.read('github',prefix+'/git/ref/heads/main')['object']['sha']
        return {'actions':reader.read('github',prefix+'/actions/permissions'),
                'workflow_permissions':reader.read('github',prefix+'/actions/permissions/workflow'),
                'workflows':reader.pages('github',prefix+'/actions/workflows',member='workflows'),
                'validation_source':inspected(revision)}
    return current,rulesets,staging


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_subparsers(dest='action',required=True)
    apply=actions.add_parser('apply',help='require an authentic external decision and fresh complete before-image')
    apply.add_argument('--request',required=True,type=Path)
    apply.add_argument('--operation',required=True,choices=sorted(SUPPORTED))
    apply.add_argument('--project-id',type=int)
    apply.add_argument('--workflow-id',type=int)
    apply.add_argument('--operator-root',required=True,type=Path)
    apply.add_argument('--broker-pins',required=True,type=Path)
    apply.add_argument('--output',required=True,type=Path)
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
        current,rulesets,staging=observers(broker,request,args.operator_root)
        def standard():
            path=ROOT/'.github/standards/bijux-std.sha'
            require(path.resolve()==path and path.is_file(),'Ordinary accepted standard pin required')
            return {'repository':'bijux/bijux-std','revision':path.read_text().strip()}
        with IntentStore(root),IntentStore(root/'intents') as store,DecisionLedger(root/'decisions') as ledger:
            result=controller.apply(request,args.operation,store=store,ledger=ledger,broker=broker,
                observe=current,observe_rulesets=rulesets,observe_validation=staging,
                runner=cli.runner,standard=standard,project_id=args.project_id,workflow_id=args.workflow_id,
                observe_runtime=lambda identifier:runtime.observe(Census(broker),identifier),
                observe_workflows=lambda repository:Census(broker).pages('github',
                    'repos/'+repository+'/actions/workflows',member='workflows'))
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
