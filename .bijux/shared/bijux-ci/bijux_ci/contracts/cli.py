"""Run isolated discovery and partitions; validate with an independently retained population."""
from __future__ import annotations
import json
from pathlib import Path
import subprocess
import sys
from .discovery import require, discover
from .partitioning import configured_partitions
from .execution import run_partition
from .coverage import verify_coverage
from .receipts import publish_receipt,read_receipt
import argparse
ROOT=Path(__file__).resolve().parents[4]


def artifact_output(path,root):
    root=Path(root).resolve();path=Path(path).absolute()
    require(not any(parent.is_symlink() for parent in (path,*path.parents)),
            'Contract output must use ordinary non-symlink artifact paths')
    resolved=path.resolve()
    require(resolved.is_relative_to(root/'artifacts') and resolved!=root/'artifacts',
            'Contract output must remain under its repository artifacts directory')
    require(not path.exists(),'Preserve existing contract partition evidence')
    return path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    subparsers=parser.add_subparsers(dest='operation',required=True)
    run=subparsers.add_parser('run')
    run.add_argument('--compact',action='store_true',help='retain universe digest/count instead of repeated full IDs')
    run.add_argument('--root',type=Path,default=ROOT)
    run.add_argument('--partition-index',type=int,required=True)
    run.add_argument('--partition-count',type=int,default=configured_partitions())
    run.add_argument('--output',type=Path,required=True)
    discovery=subparsers.add_parser('discover')
    discovery.add_argument('--compact',action='store_true',help='admit the compact contract evidence budget')
    discovery.add_argument('--root',type=Path,default=ROOT)
    discovery.add_argument('--output',type=Path,required=True)
    verify=subparsers.add_parser('verify')
    verify.add_argument('--discovery',type=Path,required=True)
    verify.add_argument('--source',required=True)
    verify.add_argument('--receipt',type=Path,action='append',required=True)
    verify.add_argument('--partition-count',type=int,default=configured_partitions())
    verify.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    owner=args.root if args.operation in {'run','discover'} else ROOT
    try:
        output=artifact_output(args.output,owner)
    except (ValueError,OSError) as error:
        print('Contract output rejected:',error,file=sys.stderr)
        return 1
    try:
        if args.operation=='run':
            receipt=run_partition(args.root,partition_index=args.partition_index,partition_count=args.partition_count,compact=args.compact)
        elif args.operation=='discover':
            receipt=discover(args.root,compact=args.compact)
        else:
            receipt=verify_coverage([read_receipt(path) for path in args.receipt],args.source,args.partition_count,discovery=read_receipt(args.discovery))
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        receipt={'schema_version':1,'status':'failed','error':str(error)}
    artifact_output(output,owner)
    output.parent.mkdir(parents=True,exist_ok=True)
    artifact_output(output,owner)
    publish_receipt(output,receipt)
    return 0 if receipt['status']=='passed' else 1

if __name__=='__main__':raise SystemExit(main())
