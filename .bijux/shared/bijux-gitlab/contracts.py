"""Compatibility entry point for historical GitLab contract receipts.

New aggregate producers use the neutral validator with independent discovery.
The historical union interface remains available for accepted archive readers.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bijux-ci'))
from bijux_ci.contracts.discovery import MAX_CASES, require, source_head, flatten, discover
from bijux_ci.contracts.partitioning import PARTITION_COUNT, configured_partitions, partition_number, measured_layout, assigned_partition, universe_digest
from bijux_ci.contracts.execution import CaseResult, run_partition
from bijux_ci.contracts.cli import artifact_output
from bijux_ci.contracts.receipts import publish_receipt,read_receipt
from bijux_ci.contracts.coverage import verify_coverage as independent_coverage
import re
import argparse
import json
import subprocess
ROOT=Path(__file__).resolve().parents[2]

def historical_coverage(receipts,expected_source,expected_partitions=PARTITION_COUNT):
    partition_number(0,expected_partitions)
    require(isinstance(expected_source,str) and re.fullmatch(r'[a-f0-9]{40}',expected_source),'Expected immutable contract source commit is required')
    require(isinstance(receipts,list) and len(receipts)==expected_partitions,'Every contract partition receipt is required exactly once')
    require(all(isinstance(row,dict) for row in receipts),'Native contract receipts must be objects')
    universe=receipts[0].get('universe_ids')
    require(isinstance(universe,list) and 0<len(universe)<=MAX_CASES,'Complete bounded unittest universe is required')
    require(all(isinstance(name,str) and name for name in universe) and len(set(universe))==len(universe),'Duplicate or malformed unittest universe')
    digest=universe_digest(universe);seen_indices=set();executed=[];partitions=[]
    for receipt in receipts:
        require(type(receipt.get('schema_version')) is int and receipt['schema_version']==1
                and receipt.get('status')=='passed','Contract partition did not qualify')
        index,count=receipt.get('partition_index'),receipt.get('partition_count')
        partition_number(index,count)
        require(count==expected_partitions and index not in seen_indices,'Missing duplicate or inconsistent contract partition')
        seen_indices.add(index)
        require(receipt.get('source_head')==expected_source and receipt.get('universe_ids')==universe
                and receipt.get('universe_sha256')==digest,'Contract partition source or complete universe differs')
        require(all(receipt.get(key)==[] for key in ('failures','errors','skips','expected_failures','unexpected_successes','discovery_errors')),
                'Failed errored skipped or incomplete discovery cannot qualify contract coverage')
        expected=[name for name in universe if assigned_partition(name,count)==index]
        require(receipt.get('expected_ids')==expected and receipt.get('executed_ids')==expected,'Contract execution differs from its complete assigned case set')
        results=receipt.get('case_results')
        require(isinstance(results,list) and len(results)==len(expected)
                and all(isinstance(row,dict) for row in results)
                and [row.get('id') for row in results]==expected
                and all(row.get('status')=='passed' for row in results),'Every assigned contract case must actually pass')
        executed.extend(expected)
        partitions.append({'partition_index':index,'expected_cases':len(expected),'executed_cases':len(results)})
    require(seen_indices==set(range(expected_partitions)) and len(executed)==len(universe)
            and len(set(executed))==len(executed) and set(executed)==set(universe),'Contract partition union is not exact disjoint complete coverage')
    return {'schema_version':1,'status':'passed','source_head':expected_source,'partition_count':expected_partitions,
        'universe_ids':list(universe),'universe_sha256':digest,'expected_cases':len(universe),'executed_cases':len(executed),
        'partitions':sorted(partitions,key=lambda row:row['partition_index'])}

def verify_coverage(receipts,expected_source,expected_partitions=PARTITION_COUNT,*,discovery=None):
    if discovery is None:
        return historical_coverage(receipts,expected_source,expected_partitions)
    return independent_coverage(receipts,expected_source,expected_partitions,discovery=discovery)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    subparsers=parser.add_subparsers(dest='operation',required=True)
    run=subparsers.add_parser('run')
    run.add_argument('--root',type=Path,default=ROOT)
    run.add_argument('--partition-index',type=int,required=True)
    run.add_argument('--partition-count',type=int,default=configured_partitions())
    run.add_argument('--output',type=Path,required=True)
    verify=subparsers.add_parser('verify')
    verify.add_argument('--source',required=True)
    verify.add_argument('--receipt',type=Path,action='append',required=True)
    verify.add_argument('--partition-count',type=int,default=configured_partitions())
    verify.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    owner=args.root if args.operation=='run' else ROOT
    try:
        output=artifact_output(args.output,owner)
    except (ValueError,OSError) as error:
        print('Contract output rejected:',error,file=sys.stderr)
        return 1
    try:
        if args.operation=='run':
            receipt=run_partition(args.root,partition_index=args.partition_index,partition_count=args.partition_count)
        else:
            receipt=verify_coverage([read_receipt(path) for path in args.receipt],args.source,args.partition_count)
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        receipt={'schema_version':1,'status':'failed','error':str(error)}
    artifact_output(output,owner)
    output.parent.mkdir(parents=True,exist_ok=True)
    artifact_output(output,owner)
    publish_receipt(output,receipt)
    return 0 if receipt['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
