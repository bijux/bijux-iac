"""Execute a source-bound atomic operation using externally admitted host custody."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess

from scripts.governance.transition import cli,controller,preflight
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.decisions import DecisionLedger
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.gitlab import runtime
from scripts.governance.transition.observations import Census
from scripts.governance.transition.providers import Broker,TransportError
from scripts.inventory.repositories import ROOT

SUPPORTED={'freeze-admission','restore-admission','freeze-gitlab-writers',
           'restore-gitlab-writers','fence-ci-runtime','restore-ci-runtime','quarantine-workflows',
           'install-native-policy','remove-prospective-native-policy'}
SUPPORTED|={'restrict-validation-permissions','enable-validation-workflow',
            'enable-read-only-validation','disable-validation-execution','freeze-native-policy'}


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
    try:
        packet=cli.ordinary_json(args.request)
        require(isinstance(packet,dict) and set(packet)=={'request','census','application_ready','external_decision_required'}
                and packet['application_ready'] is False and packet['external_decision_required'] is True,
                'Exact nonaccepting review packet required')
        request=packet['request'];root=args.operator_root.absolute()
        require(root.resolve()==root and not root.is_relative_to(ROOT.resolve()),
                'Operator custody must be ordinary and outside candidate checkout')
        broker=Broker(cli.ordinary_json(args.broker_pins),write_enabled=False)
        def standard():
            path=ROOT/'.github/standards/bijux-std.sha'
            require(path.resolve()==path and path.is_file(),'Ordinary accepted standard pin required')
            return {'repository':'bijux/bijux-std','revision':path.read_text().strip()}
        with IntentStore(root),IntentStore(root/'intents') as store,DecisionLedger(root/'decisions') as ledger:
            result=controller.apply(request,args.operation,store=store,ledger=ledger,broker=broker,
                observe=lambda:preflight.observe(Census(broker),request['repository']['name'],
                    validation_source='validation_source' in request['before']
                        and request['before']['validation_source'].get('status')!='not-required-for-execution-disable',
                    execution_disable_only=request['before'].get('validation_source',{}).get('status')=='not-required-for-execution-disable',
                    operator_root=args.operator_root if 'retained_custody' in request['before'] else None,
                    retained_request=request['before'].get('retained_custody',{}).get('source_request_sha256')),
                runner=cli.runner,standard=standard,project_id=args.project_id,workflow_id=args.workflow_id,
                observe_runtime=lambda identifier:runtime.observe(Census(broker),identifier),
                observe_workflows=lambda repository:Census(broker).pages('github',
                    'repos/'+repository+'/actions/workflows',member='workflows'))
        cli.retain_output(args.output,result)
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        value={'status':'unavailable','error_type':type(error).__name__,
               'mutation_disposition':'unconfirmed; inspect retained operator custody'}
        if isinstance(error,TransportError):value.update(provider=error.provider,http_status=error.status)
        print(json.dumps(value,sort_keys=True));return 1
    print(json.dumps({'status':'verified-operation','operation':args.operation,
                      'request_sha256':result['request_sha256'],'remote_writes':True},sort_keys=True))
    return 0


if __name__=='__main__':raise SystemExit(main())
