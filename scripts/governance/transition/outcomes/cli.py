"""Prepare or externally admit a later observed native effect without any provider write."""
import argparse
import json
from pathlib import Path
import subprocess
import time

from scripts.governance.transition import cli,operator,requests
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.outcomes import controller,custody
from scripts.governance.transition.providers import Broker,InvocationBudget,TARGETS,TransportError
from scripts.inventory.repositories import ROOT


def standard():
    path=ROOT/'.github/standards/bijux-std.sha'
    require(path.resolve()==path and path.is_file(),'Ordinary accepted standard pin required')
    value={'repository':'bijux/bijux-std','revision':path.read_text().strip()}
    requests.revision(value['revision']);return value


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_subparsers(dest='action',required=True)
    prepare=actions.add_parser('prepare',help='observe current effect and retain a nonaccepting review packet')
    prepare.add_argument('--repository',required=True,choices=sorted(TARGETS))
    prepare.add_argument('--uncertain-request',required=True)
    prepare.add_argument('--lifetime',type=int,default=3600)
    adopt=actions.add_parser('adopt',help='require a distinct authentic external user decision')
    adopt.add_argument('--request',required=True,type=Path)
    for action in (prepare,adopt):
        action.add_argument('--operator-root',required=True,type=Path)
        action.add_argument('--broker-pins',required=True,type=Path)
        action.add_argument('--output',required=True,type=Path)
    args=parser.parse_args(argv);budget=None
    try:
        cli.runner()
        if args.action=='adopt':
            packet=cli.ordinary_json(args.request)
            require(isinstance(packet,dict) and set(packet)=={'request','inspection','transport',
                    'application_ready','external_decision_required'}
                    and packet['application_ready'] is False and packet['external_decision_required'] is True,
                    'Exact nonaccepting outcome review packet required')
            request=requests.validate(packet['request'],now=int(time.time()));before=custody.reviewed(request)
            require(isinstance(packet['inspection'],dict),'Complete displayed uncertainty required')
            shown=dict(packet['inspection']);claimed=shown.pop('sha256',None)
            require(claimed==before['uncertain_custody_sha256']==requests.digest(shown),
                    'Displayed uncertainty differs from the independently approved request')
            repository=request['repository']['name'];old_sha=before['uncertain_request_sha256']
        else:repository=args.repository;old_sha=args.uncertain_request
        old=controller.original_request(args.operator_root,old_sha,repository)
        budget=InvocationBudget()
        broker=Broker(cli.ordinary_json(args.broker_pins),execute=budget,write_enabled=False)
        from contextlib import ExitStack
        with ExitStack() as context:
            source_parser=None
            if old['before'].get('validation_source',{}).get('parser_policy_sha256') is not None:
                from scripts.governance.transition.decisions import DecisionLedger
                from scripts.governance.transition.qualification import session
                ledger=context.enter_context(DecisionLedger(args.operator_root/'decisions'))
                source_parser=session.source_parser(args.operator_root,repository,ledger=ledger,broker=broker,clock=time.time)
            observe,_,_=operator.observers(broker,old,args.operator_root,source_parser=source_parser)
            if args.action=='prepare':
                request,inspection=controller.prepare(args.operator_root,old_sha,repository,
                    observe=observe,runner=cli.runner,standard=standard,lifetime=args.lifetime)
                value={'request':request,'inspection':inspection,'transport':budget.observation(),
                       'application_ready':False,'external_decision_required':True}
            else:
                value=controller.adopt(request,args.operator_root,broker=broker,observe=observe,
                                       runner=cli.runner,standard=standard)
                value['transport']=budget.observation()
        cli.retain_output(args.output,value)
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        value={'status':'unavailable','error_type':type(error).__name__,'remote_writes':False,
               'custody_disposition':'unconfirmed; inspect retained original and later records'}
        if isinstance(error,TransportError):value.update(provider=error.provider,http_status=error.status)
        if budget is not None:value['transport']=budget.observation()
        print(json.dumps(value,sort_keys=True));return 1
    print(json.dumps({'status':'review-packet-retained' if args.action=='prepare' else 'reconciled-current-effect',
                      'remote_writes':False,'writer_grants':False},sort_keys=True))
    return 0


if __name__=='__main__':raise SystemExit(main())
