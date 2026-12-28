"""Prepare private read-only transition packets; execution needs external custody."""
from __future__ import annotations
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import time

from scripts.governance.transition import preflight, requests
from scripts.governance.transition.github.admission import canonical, require
from scripts.governance.transition.observations import operator_census
from scripts.governance.transition.providers import Broker, TARGETS, TransportError,InvocationBudget
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json


def ordinary_json(path):
    selected=Path(path).absolute()
    require(selected.resolve()==selected and selected.is_file() and selected.stat().st_size<=1024*1024,
            'Ordinary bounded JSON input required')
    return strict_json(selected.read_bytes())


def runner(root=ROOT):
    root=Path(root).resolve()
    require((root/'.git').is_dir() and (root/'.git').resolve()==root/'.git',
            'Physical reviewed runner repository required')
    environment={key:value for key,value in os.environ.items() if not key.startswith('GIT_')}
    environment.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull)
    def git(*arguments):
        result=subprocess.run(['git','--no-optional-locks','-c','core.fsmonitor=false',*arguments],
            cwd=root,env=environment,capture_output=True,check=False,timeout=30)
        require(result.returncode==0,'Reviewed runner Git observation is unavailable')
        return result.stdout.decode().strip()
    require(git('rev-parse','--show-toplevel')==str(root)
            and git('rev-parse','--absolute-git-dir')==str(root/'.git'),
            'Runner Git reads were redirected')
    require(git('config','--local','--get','remote.origin.url') in {
        'git@github.com:bijux/bijux-iac.git','https://github.com/bijux/bijux-iac.git'},
        'Runner origin must be the official IaC GitHub source')
    require(not git('status','--porcelain','--untracked-files=normal'),
            'Reviewed runner checkout must be clean')
    selected=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
    requests.revision(selected);requests.revision(tree)
    return {'repository':'bijux/bijux-iac','revision':selected,'tree':tree}


def prepare(observed, *, selected_runner, standard, scope, operations, now, lifetime=3600):
    require(not observed['unavailable'],'Required writer surfaces are unavailable')
    require(type(lifetime) is int and 0<lifetime<=24*60*60,'Bounded request lifetime required')
    repository=observed['repository']
    payload={'schema':1,'request_id':secrets.token_hex(16),
             'repository':{'name':repository,'id':TARGETS[repository],'owner_id':222414480,
                           'ref':'refs/heads/main' if repository in requests.FOUNDATIONS
                                 else 'refs/heads/authority-rehearsal'},
             'scope':scope,'runner':selected_runner,'standard':standard,'sources':observed['sources'],
             'issued_at':now,'expires_at':now+lifetime,'before':observed,
             'allowed_operations':operations,'recovery':requests.RECOVERY}
    return requests.seal(payload,now=now)


def retain_output(path,value):
    selected=Path(path).absolute();parent=selected.parent
    require(parent.resolve()==parent and selected.resolve()==selected
            and selected.is_relative_to(ROOT/'artifacts'),
            'Transition output must remain ordinary repository artifacts')
    parent.mkdir(parents=True,exist_ok=True)
    descriptor=os.open(selected,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(descriptor,'wb') as stream:
        stream.write(canonical(value)+b'\n');stream.flush();os.fsync(stream.fileno())


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository',required=True,choices=sorted(TARGETS))
    parser.add_argument('--broker-pins',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--scope',required=True,choices=['foundation-qualification','foundation-transition','isolated-rehearsal'])
    parser.add_argument('--operation',action='append',required=True,
                        choices=sorted(requests.OPERATIONS-requests.OUTCOME_OPERATIONS-requests.POLICY_OPERATIONS))
    parser.add_argument('--lifetime',type=int,default=3600)
    parser.add_argument('--operator-root',type=Path)
    parser.add_argument('--production-parser',action='store_true',
                        help='use the separately user-admitted production policy parser for source inspection')
    parser.add_argument('--retained-request',help='original observed request digest; historical facts only')
    args=parser.parse_args(argv)
    try:
        selected_runner=runner()
        pin=ROOT/'.github/standards/bijux-std.sha'
        require(pin.resolve()==pin and pin.is_file(),'Ordinary accepted standard pin required')
        standard={'repository':'bijux/bijux-std','revision':pin.read_text().strip()}
        requests.revision(standard['revision'])
        # This command has no switch that enables mutation or writes decisions.
        budget=InvocationBudget()
        broker=Broker(ordinary_json(args.broker_pins),write_enabled=False,execute=budget)
        census=operator_census(broker)
        staging=set(args.operation)&{'restrict-validation-permissions','enable-validation-workflow','enable-read-only-validation','install-validation-event-policy','remove-validation-event-policy'}
        with ExitStack() as context:
            source_parser=None
            if args.production_parser:
                require(bool(staging) and args.operator_root is not None,
                        'Explicit production source parser requires staging and private operator custody')
                from scripts.governance.transition.decisions import DecisionLedger
                from scripts.governance.transition.qualification import session
                ledger=context.enter_context(DecisionLedger(args.operator_root/'decisions'))
                source_parser=session.source_parser(args.operator_root,args.repository,ledger=ledger,broker=broker,clock=time.time)
            observed=preflight.observe(census,args.repository,validation_source=bool(staging),
                execution_disable_only=not staging and 'disable-validation-execution' in args.operation,
                operator_root=args.operator_root if args.retained_request is not None else None,
                retained_request=args.retained_request,source_parser=source_parser)
            require(args.production_parser or (args.operator_root is None)==(args.retained_request is None),
                    'Historical custody requires its explicit root and original request digest')
        try:
            packet=prepare(observed,selected_runner=selected_runner,standard=standard,
                           scope=args.scope,operations=args.operation,now=int(time.time()),lifetime=args.lifetime)
        except ValueError:
            retain_output(args.output,{'status':'incomplete-review-packet','observed':observed,
                          'candidate_runner':selected_runner,'standard':standard,'census':census.receipt(),
                          'transport':budget.observation(),
                          'application_ready':False,'external_decision_required':True})
            print(json.dumps({'status':'incomplete-review-packet','application_ready':False,
                              'remote_writes':False},sort_keys=True));return 1
        retain_output(args.output,{'request':packet,'census':census.receipt(),'transport':budget.observation(),
                      'application_ready':False,'external_decision_required':True})
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        # Provider bodies, CLI stderr and private before-images never go to logs.
        result={'status':'unavailable','application_ready':False,'remote_writes':False,
                'error_type':type(error).__name__}
        if isinstance(error,TransportError):
            result.update(provider=error.provider,http_status=error.status)
        print(json.dumps(result,sort_keys=True));return 1
    print(json.dumps({'status':'review-packet-retained','application_ready':False,'remote_writes':False},sort_keys=True))
    return 0


if __name__=='__main__':raise SystemExit(main())
