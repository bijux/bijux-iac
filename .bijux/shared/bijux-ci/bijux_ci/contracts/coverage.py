"""Validate partition coverage against an independent immutable discovery population."""
from __future__ import annotations
import re
from .discovery import MAX_CASES, require
from .population import identifiers as bounded_identifiers,collect_identifiers
from .partitioning import partition_number, assigned_partition, universe_digest, layout_snapshot


def verify_coverage(receipts,expected_source,expected_partitions=None,*,discovery):
    layout=layout_snapshot()
    expected_partitions=layout['partition_count'] if expected_partitions is None else expected_partitions
    partition_number(0,expected_partitions)
    require(isinstance(expected_source,str) and re.fullmatch(r'[a-f0-9]{40}',expected_source),'Expected immutable contract source commit is required')
    require(isinstance(receipts,list) and len(receipts)==expected_partitions,'Every contract partition receipt is required exactly once')
    require(all(isinstance(row,dict) for row in receipts),'Native contract receipts must be objects')
    compact=all(row.get('schema_version')==2 for row in receipts)
    validate_discovery(discovery,expected_source,layout=layout,compact=compact,partition_count=expected_partitions)
    universe=discovery['universe_ids']
    require(isinstance(universe,list) and 0<len(universe)<=MAX_CASES,'Complete bounded unittest universe is required')
    require(all(isinstance(name,str) and name for name in universe) and len(set(universe))==len(universe),'Duplicate or malformed unittest universe')
    digest=universe_digest(universe);seen_indices=set();executed=[];partitions=[]
    groups=[[] for _ in range(expected_partitions)]
    for name in universe:groups[assigned_partition(name,expected_partitions,layout=layout)].append(name)
    for receipt in receipts:
        require(type(receipt.get('schema_version')) is int and receipt['schema_version'] in {1,2}
                and receipt.get('status')=='passed','Contract partition did not qualify')
        index,count=receipt.get('partition_index'),receipt.get('partition_count')
        partition_number(index,count)
        require(count==expected_partitions and index not in seen_indices,'Missing duplicate or inconsistent contract partition')
        seen_indices.add(index)
        require(receipt.get('source_head')==expected_source and receipt.get('layout_sha256')==discovery['layout_sha256']
                and receipt.get('universe_sha256')==digest,'Contract partition source or complete universe differs')
        if receipt['schema_version']==1:
            require(receipt.get('universe_ids')==universe,'Partition universe differs from independent discovery')
        else:
            require('universe_ids' not in receipt and type(receipt.get('universe_count')) is int
                    and receipt['universe_count']==len(universe),
                    'Compact receipt must bind exactly the independent complete universe')
        require(all(receipt.get(key)==[] for key in ('failures','errors','skips','expected_failures','unexpected_successes','discovery_errors')),
                'Failed errored skipped or incomplete discovery cannot qualify contract coverage')
        expected=groups[index]
        require(receipt.get('expected_ids')==expected and receipt.get('executed_ids')==expected,'Contract execution differs from its complete assigned case set')
        results=receipt.get('case_results')
        require(isinstance(results,list) and len(results)==len(expected)
                and all(isinstance(row,dict) for row in results)
                and [row.get('id') for row in results]==expected
                and all(row.get('status')=='passed' and type(row.get('duration_ns')) is int
                        and row['duration_ns']>=0 for row in results),'Every assigned contract case must actually pass')
        executed.extend(expected)
        partitions.append({'partition_index':index,'expected_cases':len(expected),'executed_cases':len(results)})
    require(seen_indices==set(range(expected_partitions)) and len(executed)==len(universe)
            and len(set(executed))==len(executed) and set(executed)==set(universe),'Contract partition union is not exact disjoint complete coverage')
    return {'schema_version':1,'status':'passed','source_head':expected_source,'partition_count':expected_partitions,
        'universe_ids':list(universe),'universe_sha256':digest,'expected_cases':len(universe),'executed_cases':len(executed),
        'partitions':sorted(partitions,key=lambda row:row['partition_index']),'discovery':discovery}


def layout_digest(*,layout=None):
    return (layout_snapshot() if layout is None else layout)['sha256']


def discovery_record(identifiers,source,*,layout=None,compact=False):
    layout=layout_snapshot() if layout is None else layout
    identifiers=collect_identifiers(identifiers,layout['partition_count'],compact=compact)
    result=dict(schema_version=1,status='passed',source_head=source,universe_ids=list(identifiers),
                universe_sha256=universe_digest(identifiers),layout_sha256=layout_digest(layout=layout),discovery_errors=[])
    validate_discovery(result,source,layout=layout,compact=compact)
    return result


def validate_discovery(record,source,*,layout=None,compact=False,partition_count=None):
    require(isinstance(source,str) and re.fullmatch(r"[a-f0-9]{40}",source),
            "Independent discovery requires an immutable source")
    require(isinstance(record,dict) and type(record.get('schema_version')) is int
            and record['schema_version']==1 and record.get('status')=='passed'
            and record.get('source_head')==source and record.get('discovery_errors')==[],
            'Independent discovery owner is missing incomplete or stale')
    layout=layout_snapshot() if layout is None else layout
    identifiers=record.get('universe_ids')
    require(isinstance(identifiers,list) and 0<len(identifiers)<=MAX_CASES
            and all(isinstance(name,str) and 0<len(name)<=4096 and '\x00' not in name for name in identifiers)
            and len(set(identifiers))==len(identifiers), 'Independent discovery population is invalid')
    bounded_identifiers(identifiers,layout['partition_count'] if partition_count is None else partition_count,compact=compact)
    require(record.get('universe_sha256')==universe_digest(identifiers)
            and record.get('layout_sha256')==layout_digest(layout=layout), 'Independent discovery universe or layout changed')
    return record
