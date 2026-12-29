"""Execute assigned cases while retaining unittest fixture order and all outcomes."""
from __future__ import annotations
import os
from pathlib import Path
import sys
import unittest
import time
from .coverage import layout_digest
from .discovery import MAX_CASES, require, source_head, flatten
from .population import cases as bounded_cases
from .partitioning import PARTITION_COUNT, partition_number, assigned_partition, universe_digest, layout_snapshot


def partition_receipt(receipt,compact):
    require(type(compact) is bool,'Explicit contract receipt representation required')
    if not compact:return receipt
    value={key:item for key,item in receipt.items() if key!='universe_ids'}
    value.update(schema_version=2,universe_count=len(receipt['universe_ids']))
    return value


class CaseResult(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.case_results=[]
        self._active={}
        self._started={}

    def startTest(self,test):
        super().startTest(test)
        row={'id':test.id(),'status':'running'}
        self.case_results.append(row);self._active[id(test)]=row
        self._started[id(test)] = time.monotonic_ns()

    def stopTest(self,test):
        started = self._started.pop(id(test))
        self._active[id(test)]['duration_ns'] = time.monotonic_ns() - started
        super().stopTest(test)

    def mark(self,test,status):
        if id(test) in self._active:self._active[id(test)]['status']=status

    def addSuccess(self,test):
        self.mark(test,'passed');super().addSuccess(test)

    def addFailure(self,test,error):
        self.mark(test,'failed');super().addFailure(test,error)

    def addError(self,test,error):
        self.mark(test,'error');super().addError(test,error)

    def addSkip(self,test,reason):
        self.mark(test,'skipped');super().addSkip(test,reason)

    def addExpectedFailure(self,test,error):
        self.mark(test,'expected_failure');super().addExpectedFailure(test,error)
        if self.failfast:self.stop()

    def addUnexpectedSuccess(self,test):
        self.mark(test,'unexpected_success');super().addUnexpectedSuccess(test)

    def addSubTest(self,test,subtest,error):
        if error is not None:self.mark(test,'failed' if issubclass(error[0],test.failureException) else 'error')
        super().addSubTest(test,subtest,error)


def run_partition(root,*,partition_index,partition_count=None,stream=None,compact=False):
    layout=layout_snapshot()
    partition_count=layout['partition_count'] if partition_count is None else partition_count
    partition_number(partition_index,partition_count)
    root=Path(root).resolve();head=source_head(root)
    receipt={'schema_version':1,'status':'failed','source_head':head,'partition_count':partition_count,
        'layout_sha256':layout_digest(layout=layout),'partition_index':partition_index,'universe_ids':[],'universe_sha256':universe_digest([]),
        'expected_ids':[],'executed_ids':[],'case_results':[],'failures':[],'errors':[],'skips':[],
        'expected_failures':[],'unexpected_successes':[],'discovery_errors':[],
        'limits':['Provider job, artifact and runtime provenance belong to the containing native job.']}
    previous_path=list(sys.path);previous_directory=Path.cwd()
    try:
        os.chdir(root)
        sys.path[:0]=[str(root),str(root/'tests')]
        loader=unittest.TestLoader()
        try:
            cases=bounded_cases(flatten(loader.discover(start_dir=str(root/'tests'),pattern='test_*.py')),
                                partition_count,maximum=MAX_CASES,compact=compact)
        except (Exception,SystemExit) as error:
            receipt['discovery_errors']=[type(error).__name__+': '+str(error)]
            return partition_receipt(receipt,compact)
        identifiers=[case.id() for case in cases]
        receipt['universe_ids']=identifiers;receipt['universe_sha256']=universe_digest(identifiers)
        receipt['discovery_errors']=list(loader.errors)
        if not identifiers or len(identifiers)>MAX_CASES:
            receipt['discovery_errors'].append('Complete bounded nonempty unittest universe is required')
        if len(set(identifiers))!=len(identifiers):
            receipt['discovery_errors'].append('Duplicate unittest case identifiers in complete discovery')
        if receipt['discovery_errors']:return partition_receipt(receipt,compact)
        selected=[case for case in cases if assigned_partition(case.id(),partition_count,layout=layout)==partition_index]
        receipt['expected_ids']=[case.id() for case in selected]
        # Keeping discovery order preserves unittest's module/class fixture lifecycle.
        result=unittest.TextTestRunner(stream=stream or sys.stderr,verbosity=2,failfast=True,resultclass=CaseResult).run(unittest.TestSuite(selected))
        receipt['case_results']=result.case_results
        receipt['executed_ids']=[row['id'] for row in result.case_results]
        for key in ('failures','errors','expected_failures'):
            values=getattr(result,'expectedFailures' if key=='expected_failures' else key)
            receipt[key]=[{'id':case.id(),'detail':detail} for case,detail in values]
        receipt['skips']=[{'id':case.id(),'reason':reason} for case,reason in result.skipped]
        receipt['unexpected_successes']=[case.id() for case in result.unexpectedSuccesses]
        if (not any(receipt[key] for key in ('failures','errors','skips','expected_failures','unexpected_successes'))
                and receipt['executed_ids']==receipt['expected_ids']
                and all(row['status']=='passed' for row in result.case_results)):
            receipt['status']='passed'
        require(source_head(root)==head,'Contract source changed during partition execution')
    finally:
        sys.path[:]=previous_path;os.chdir(previous_directory)
    return partition_receipt(receipt,compact)
