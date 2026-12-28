"""Account for every prerequisite before emitting an unsigned candidate report."""
from __future__ import annotations
import json
from scripts.inventory.repositories import ROOT
from scripts.standards.ci import load_ci
from scripts.standards.source import require
from scripts.io.json import strict_json
from scripts.validation.github import evidence,identity
from scripts.validation.github.configuration import current
from scripts.validation.github.contracts import DUTIES,GOVERNANCE,OWNERS,SIGNER


def prerequisites(environment):
    needs=strict_json(environment.get('BIJUX_VALIDATION_NEEDS','').encode())
    require(isinstance(needs,dict) and set(needs)==set(DUTIES)
        and all(isinstance(row,dict) and row.get('result')=='success' for row in needs.values()),
        'Every infrastructure prerequisite must succeed, including cancelled and failed duties')
    return needs


def population(frame,family):
    jobs=frame['jobs']['jobs'];future=[row for row in jobs if row.get('name')==SIGNER]
    require(len(future)<=1,'Future signer is duplicated')
    if future:
        row=future[0]
        require(row.get('status') in {'queued','waiting','pending'} and row.get('conclusion') is None
            and row.get('started_at') is None,'Future signer executed before governance completed')
    remaining=[row for row in jobs if row.get('name')!=SIGNER]
    return family.population(OWNERS,{**frame,'jobs':{'total_count':len(remaining),'jobs':remaining}},active_report=GOVERNANCE)


def run(environment,*,root=ROOT,modules=None,api=None,observe=identity.observe,config=None):
    modules=modules or load_ci(root);api=api or modules[-1].NativeAPI(environment.get('GITHUB_REPOSITORY'),environment.get('BIJUX_NATIVE_READ_TOKEN',''))
    config=current(root) if config is None else config
    folder=root/'artifacts/validation/governance';folder.mkdir(parents=True,exist_ok=True)
    path=folder/'governance.json'
    try:
        prerequisites(environment)
        observed,before=observe(root,environment,GOVERNANCE,api=api,modules=modules,with_frame=True)
        owners=population(before,modules[2])
        originals=evidence.collect(api,before,observed,config,archive_members=modules[3].archive_members)
        refreshed,after=observe(root,environment,GOVERNANCE,api=api,modules=modules,with_frame=True)
        require(observed==refreshed and owners==population(after,modules[2]),'Native ownership changed during governance collection')
        value={'schema':1,'validation':'passed','report_completion':'pending','origin_verification':'unavailable',
               'native':observed,'native_owners':owners,**originals}
    except Exception as error:
        path.write_text(json.dumps({'schema':1,'validation':'failed','error_type':type(error).__name__,
            'application_ready':False,'remote_writes':False})+'\n')
        raise ValueError('Complete infrastructure governance evidence is unavailable') from None
    path.write_text(json.dumps(value,sort_keys=True,separators=(',',':'))+'\n');return value
