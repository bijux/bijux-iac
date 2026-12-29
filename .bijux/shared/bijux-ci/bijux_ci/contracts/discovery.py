"""Discover the exact immutable candidate case population without executing cases."""
from __future__ import annotations
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from .population import MAX_CASES,require,cases as bounded_cases


def source_head(root):
    git=lambda *args:subprocess.check_output(['git',*args],cwd=root,text=True).strip()
    require(Path(git('rev-parse','--show-toplevel')).resolve()==root,'Contract discovery must run from its actual repository root')
    head=git('rev-parse','HEAD')
    require(re.fullmatch(r'[a-f0-9]{40}',head),'Actual immutable contract source commit is required')
    require(not git('status','--porcelain','--untracked-files=normal'),'Contract source differs from its clean immutable checkout')
    return head


def flatten(suite):
    for value in suite:
        if isinstance(value,unittest.TestSuite):yield from flatten(value)
        else:
            require(isinstance(value,unittest.TestCase),'Discovery returned a non-case unittest execution')
            yield value


def discover_cases(root,*,compact=False):
    root=Path(root).resolve(); head=source_head(root)
    previous_path=list(sys.path); previous_directory=Path.cwd()
    try:
        os.chdir(root); sys.path[:0]=[str(root),str(root/'tests')]
        loader=unittest.TestLoader()
        from .partitioning import configured_partitions
        cases=bounded_cases(flatten(loader.discover(start_dir=str(root/'tests'),pattern='test_*.py')),
                            configured_partitions(),maximum=MAX_CASES,compact=compact)
        require(not loader.errors,'Independent discovery contains import errors')
        identifiers=[case.id() for case in cases]
        require(0<len(identifiers)<=MAX_CASES and len(set(identifiers))==len(identifiers),
                'Independent discovery requires a bounded nonempty unique case population')
        require(source_head(root)==head,'Candidate source changed during independent discovery')
        return head,cases
    finally:
        sys.path[:]=previous_path; os.chdir(previous_directory)


def discover(root,*,compact=False):
    from .coverage import discovery_record
    head,cases=discover_cases(root,compact=compact)
    return discovery_record([case.id() for case in cases],head,compact=compact)
