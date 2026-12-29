"""Bind measured allocation and deterministic fallback to one physical layout."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import stat
from .discovery import MAX_CASES, require


def partition_number(index,count):
    require(type(count) is int and 1<=count<=64,'A bounded positive contract partition count is required')
    require(type(index) is int and 0<=index<count,'Contract partition index is outside its complete partition set')


def layout_snapshot():
    path=Path(__file__).with_name('layout.json')
    require(path.is_file() and not any(parent.is_symlink() for parent in (path,*path.parents)),
            'The bounded ordinary source-owned partition layout is required')
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(descriptor,'rb') as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_size<=1024*1024,'Partition layout is unbounded')
        body=stream.read(1024*1024+1);after=os.fstat(stream.fileno())
    fingerprint=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
    require(len(body)<=1024*1024 and fingerprint(before)==fingerprint(after)==fingerprint(path.lstat()),
            'Partition layout changed while its bytes were observed')
    def unique(pairs):
        result={}
        for name,value in pairs:
            require(name not in result,'Duplicate partition layout member');result[name]=value
        return result
    data=json.loads(body,object_pairs_hook=unique)
    require(isinstance(data,dict) and type(data.get('schema_version')) is int and data['schema_version']==1,
            'Contract partition layout identity is invalid')
    count=data.get('partition_count');partition_number(0,count)
    entries=data.get('assignments')
    require(isinstance(entries,dict) and 0<len(entries)<=MAX_CASES
            and all(isinstance(name,str) and 0<len(name)<=4096 and '\x00' not in name
                    and isinstance(row,list) and len(row)==2
                    and type(row[0]) is int and 0<=row[0]<count
                    and type(row[1]) is int and 0<=row[1]<=86400*1000000000
                    for name,row in entries.items()),'Contract partition layout contains invalid assignments')
    return {'partition_count':count,'assignments':entries,'sha256':hashlib.sha256(body).hexdigest()}


def configured_partitions():
    return layout_snapshot()['partition_count']


PARTITION_COUNT=configured_partitions()


def measured_layout():
    return layout_snapshot()['assignments']


def assigned_partition(case_id,partition_count=None,*,layout=None):
    layout=layout_snapshot() if layout is None else layout
    partition_count=layout['partition_count'] if partition_count is None else partition_count
    partition_number(0,partition_count)
    require(isinstance(case_id,str) and 0<len(case_id)<=4096 and '\x00' not in case_id,
            'Complete unittest case identifier is required')
    if partition_count==layout['partition_count']:
        planned=layout['assignments'].get(case_id)
        if planned is not None:return planned[0]
    return int.from_bytes(hashlib.sha256(case_id.encode('utf-8')).digest(),'big')%partition_count


def universe_digest(identifiers):
    return hashlib.sha256(json.dumps(identifiers,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
