"""Source-owned measured allocation with deterministic unknown-case assignment."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from functools import lru_cache
from .discovery import MAX_CASES, require
PARTITION_COUNT=6


def partition_number(index,count):
    require(type(count) is int and 1<=count<=64,'A bounded positive contract partition count is required')
    require(type(index) is int and 0<=index<count,'Contract partition index is outside its complete partition set')


@lru_cache(maxsize=1)
def measured_layout():
    path=Path(__file__).with_name('layout.json')
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<=1024*1024,
            'The bounded source-owned contract partition layout is required')
    data=json.loads(path.read_bytes())
    require(isinstance(data,dict) and type(data.get('schema_version')) is int
            and data['schema_version']==1 and type(data.get('partition_count')) is int
            and data['partition_count']==PARTITION_COUNT,
            'Contract partition layout identity is invalid')
    entries=data.get('assignments')
    require(isinstance(entries,dict) and 0<len(entries)<=MAX_CASES
            and all(isinstance(name,str) and 0<len(name)<=4096 and '\x00' not in name
                    and isinstance(row,list) and len(row)==2
                    and type(row[0]) is int and 0<=row[0]<PARTITION_COUNT
                    and type(row[1]) is int and 0<=row[1]<=86400*1000000000
                    for name,row in entries.items()),
            'Contract partition layout contains invalid assignments')
    return entries


def assigned_partition(case_id,partition_count=PARTITION_COUNT):
    partition_number(0,partition_count)
    require(isinstance(case_id,str) and 0<len(case_id)<=4096 and '\x00' not in case_id,'Complete unittest case identifier is required')
    if partition_count==PARTITION_COUNT:
        planned=measured_layout().get(case_id)
        if planned is not None:return planned[0]
    return int.from_bytes(hashlib.sha256(case_id.encode('utf-8')).digest(),'big')%partition_count


def universe_digest(identifiers):
    return hashlib.sha256(json.dumps(identifiers,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
