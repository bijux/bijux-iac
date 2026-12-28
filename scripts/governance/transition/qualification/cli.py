"""Prepare nonaccepting production policy or protected activation review packets."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import time
from scripts.governance.transition import cli,preflight,requests
from scripts.governance.transition.decisions import DecisionLedger
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.observations import operator_census
from scripts.governance.transition.providers import Broker,InvocationBudget
from scripts.governance.transition.qualification import policy,session
from scripts.governance.transition.qualification.parser import Parser


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare-policy','prepare-activation'])
    parser.add_argument('--repository',choices=sorted(policy.ROLES),required=True)
    parser.add_argument('--broker-pins',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--lifetime',type=int,default=3600)
    parser.add_argument('--policy',type=Path)
    parser.add_argument('--operator-root',type=Path)
    parser.add_argument('--retained-request')
    parser.add_argument('--runs',type=Path)
    parser.add_argument('--trusted-root',type=Path)
    args=parser.parse_args(argv);budget=InvocationBudget()
    try:
        broker=Broker(cli.ordinary_json(args.broker_pins),write_enabled=False,execute=budget)
        census=operator_census(broker)
        if args.action=='prepare-policy':
            require(args.policy is not None and args.runs is None and args.retained_request is None,
                    'Policy admission cannot select activation or provider mutations')
            candidate=policy.validate(cli.ordinary_json(args.policy));Parser(candidate['parser'])
            require(candidate['repository']==args.repository,'Policy candidate repository differs')
            observed={'repository':args.repository,'sources':session.sources(broker),'unavailable':[]}
            packet=cli.prepare(observed,selected_runner=cli.runner(),standard=session.standard(),
                scope='foundation-qualification',operations=[policy.OPERATION],now=int(time.time()),lifetime=args.lifetime)
            raw={key:value for key,value in packet.items() if key!='sha256'}
            raw['before']={'production_policy':candidate};packet=requests.seal(raw,now=int(time.time()))
            value={'policy':candidate,'admission_request':packet}
        else:
            require(args.policy is None and args.operator_root is not None and args.retained_request is not None
                    and args.runs is not None and args.trusted_root is not None,
                    'Actual retained custody and every production PR/manual role selection required')
            with DecisionLedger(args.operator_root/'decisions') as ledger:
                capability=session.collect(args.operator_root,args.repository,ledger=ledger,broker=broker,
                    runs=cli.ordinary_json(args.runs),trusted_root=args.trusted_root,clock=time.time)
                observed=preflight.observe(census,args.repository,validation_source=True,
                    operator_root=args.operator_root,retained_request=args.retained_request,
                    source_parser=capability.source_parser())
                observed['native_qualification']=capability.bind_fresh(observed)
                packet=cli.prepare(observed,selected_runner=cli.runner(),standard=session.standard(),
                    scope='foundation-transition',operations=['retire-legacy-admission'],
                    now=int(time.time()),lifetime=args.lifetime)
                from scripts.governance.transition.controller import proposal
                proposal(packet,observed,'retire-legacy-admission',qualification=capability)
                value={'request':packet,'census':census.receipt(),'transport':budget.observation(),
                       'application_ready':False,'external_decision_required':True}
        cli.retain_output(args.output,value)
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        print(json.dumps({'status':'unavailable','error_type':type(error).__name__,
                          'remote_writes':False,'transport':budget.observation()},sort_keys=True));return 1
    print(json.dumps({'status':'nonaccepting-review-packet','remote_writes':False,
                      'external_decision_required':True},sort_keys=True));return 0


if __name__=='__main__':raise SystemExit(main())
