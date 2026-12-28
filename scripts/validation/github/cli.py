"""Execute only native nonprivileged infrastructure validation operations."""
from __future__ import annotations
import argparse
import json
import os
from scripts.inventory.repositories import ROOT
from scripts.standards import runtime
from scripts.standards.source import ordinary
from scripts.validation.github import checkout, duties
from scripts.validation.github.contracts import DUTIES


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['setup','duty','governance'])
    parser.add_argument('--duty',choices=sorted(DUTIES))
    arguments=parser.parse_args()
    try:
        if arguments.operation=='setup':
            result=checkout.own(ROOT,os.environ['BIJUX_TESTED_SOURCE_REVISION'])
            temporary=runtime.ordinary(ROOT/'artifacts/runtime');temporary.mkdir(parents=True,exist_ok=True)
            os.environ.update(HOME=result['home'],TMPDIR=str(temporary))
            values=runtime.prepare(ROOT);values['HOME']=result['home']
            with ordinary(os.environ['GITHUB_ENV']).open('a') as stream:
                stream.write(''.join(key+'='+value+'\n' for key,value in values.items()))
        elif arguments.operation=='governance':
            from scripts.validation.github import governance
            governance.run(dict(os.environ))
        else:
            if not arguments.duty:raise ValueError('Explicit owned duty is required')
            duties.run(arguments.duty,dict(os.environ))
    except Exception as error:
        print(json.dumps({'status':'failed','operation':arguments.operation,'error_type':type(error).__name__,
                          'application_ready':False,'remote_writes':False}))
        return 1
    print(json.dumps({'status':'passed','operation':arguments.operation,'application_ready':False,'remote_writes':False}))
    return 0


if __name__=='__main__':raise SystemExit(main())
