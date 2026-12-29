"""Bound selected case iteration and the contract evidence retained by collectors."""
from __future__ import annotations
import json
import unittest

MAX_CASES=100000
MAX_UNIVERSE_BYTES=1024*1024
MAX_CONTRACT_TRANSPORT_BYTES=8*1024*1024


def require(condition,message):
    if not condition:raise ValueError(message)


def encoded_identifier(name):
    require(isinstance(name,str) and 0<len(name)<=4096 and '\x00' not in name,
            'Complete bounded native unittest identifier required')
    try:name.encode('utf-8')
    except UnicodeError:raise ValueError('Native unittest identifiers must be valid UTF-8') from None
    return len(json.dumps(name,ensure_ascii=True,separators=(',',':')).encode('ascii'))


def transport_bound(count,universe_bytes,partition_count,*,compact=False):
    require(type(partition_count) is int and 1<=partition_count<=64 and type(compact) is bool,
            'Explicit bounded partition transport population required')
    # Account for original owner receipts, discovery and repeated discovery,
    # candidate inputs and the later independently retained family projection.
    # Compact partitions retain their full selected IDs, not repeated universes.
    copies=11 if compact else 2*partition_count+11
    return copies*universe_bytes+400*count+4096*partition_count+16384


def admit_size(count,universe_bytes,partition_count,*,compact=False):
    require(universe_bytes<=MAX_UNIVERSE_BYTES
            and transport_bound(count,universe_bytes,partition_count,compact=compact)<=MAX_CONTRACT_TRANSPORT_BYTES,
            'Contract population exceeds its retained evidence transport budget')


def identifiers(values,partition_count,*,compact=False):
    require(isinstance(values,list) and 0<len(values)<=MAX_CASES,
            'Complete bounded nonempty unittest universe is required')
    seen=set();size=2
    for name in values:
        size+=encoded_identifier(name)+(1 if seen else 0)
        require(name not in seen,'Duplicate unittest case identifier')
        seen.add(name);admit_size(len(seen),size,partition_count,compact=compact)
    return size


def collect_identifiers(values,partition_count,*,compact=False):
    result=[];seen=set();size=2
    for name in values:
        require(len(result)<MAX_CASES,'Discovery exceeded its first excess identifier')
        size+=encoded_identifier(name)+(1 if seen else 0)
        require(name not in seen,'Duplicate unittest case identifier')
        seen.add(name);admit_size(len(seen),size,partition_count,compact=compact)
        result.append(name)
    require(result,'Complete nonempty unittest universe is required')
    return result


def cases(values,partition_count,*,maximum=MAX_CASES,compact=False):
    require(type(maximum) is int and 0<maximum<=MAX_CASES,'Finite native case discovery bound required')
    result=[];seen=set();size=2
    for case in values:
        require(len(result)<maximum,'Native discovery exceeded the first excess case')
        require(isinstance(case,unittest.TestCase),'Discovery returned a non-case unittest execution')
        name=case.id();size+=encoded_identifier(name)+(1 if seen else 0)
        require(name not in seen,'Duplicate unittest case identifier')
        seen.add(name);admit_size(len(seen),size,partition_count,compact=compact)
        result.append(case)
    require(result,'Complete nonempty unittest universe is required')
    return result
