"""Quarantine retained workflow identities while global execution remains disabled."""
from __future__ import annotations
import copy
import re

from scripts.governance.transition.github.admission import TARGETS,canonical,equivalent,require
from scripts.governance.transition.requests import digest,revision


def catalogue(rows):
    require(isinstance(rows,list) and len(rows)<=1000 and all(isinstance(row,dict) for row in rows),
            'Complete workflow catalogue is unavailable')
    identities=set();paths=set()
    for row in rows:
        require(type(row.get('id')) is int and row['id']>0 and row['id'] not in identities
                and isinstance(row.get('path'),str)
                and re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',row['path'])
                and row['path'] not in paths
                and row.get('state') in {'active','deleted','disabled_fork','disabled_inactivity','disabled_manually'},
                'Workflow identity, source path or execution state is unavailable')
        identities.add(row['id']);paths.add(row['path'])
    return sorted(copy.deepcopy(rows),key=lambda row:row['id'])


def plan(repository,repository_id,source_revision,rows,workflow_id):
    require(repository in TARGETS and type(repository_id) is int and repository_id==TARGETS[repository],
            'Unadmitted workflow quarantine repository')
    revision(source_revision);before_catalogue=catalogue(rows)
    selected=[row for row in before_catalogue if row['id']==workflow_id]
    require(type(workflow_id) is int and len(selected)==1 and selected[0]['state']=='active',
            'Only an actual active retained workflow may be quarantined')
    before=selected[0];after={**copy.deepcopy(before),'state':'disabled_manually'}
    value={'provider':'github','operation':'quarantine-workflows','repository':repository,
           'repository_id':repository_id,'source_revision':source_revision,'before':before,'after':after,
           'catalogue':before_catalogue,'method':'PUT',
           'endpoint':'repos/'+repository+'/actions/workflows/'+str(workflow_id)+'/disable','body':{}}
    return {**value,'sha256':digest(value)}


def execute(proposal,*,read,write,observe_current,admit,claim,retain):
    require(callable(observe_current),'Independent complete workflow catalogue required')
    value=copy.deepcopy(proposal);claimed=value.pop('sha256',None)
    require(claimed==digest(value),'Workflow quarantine descriptor changed')
    require(plan(value['repository'],value['repository_id'],value['source_revision'],
                 value['catalogue'],value['before']['id'])==proposal,
            'Workflow descriptor exceeds its quarantine-only delta')
    prefix='repos/'+value['repository']

    def boundary():
        require(read(prefix+'/actions/permissions').get('enabled') is False,
                'Global execution must remain disabled throughout quarantine')
        require(read(prefix+'/git/ref/heads/main').get('object',{}).get('sha')==value['source_revision'],
                'Workflow source revision changed')
    def unchanged():
        boundary()
        require(canonical(catalogue(observe_current(value['repository'])))==canonical(value['catalogue']),
                'Complete workflow catalogue changed before quarantine')
    unchanged()
    require(admit(copy.deepcopy(proposal)) is True,'Independent operator admission unavailable')
    unchanged()
    require(claim(copy.deepcopy(proposal)) is True,'Durable exclusive quarantine intent unavailable')
    retain({'state':'intent','descriptor':copy.deepcopy(proposal)})
    try:
        write(value['method'],value['endpoint'],{})
        actual=read(prefix+'/actions/workflows/'+str(value['before']['id']))
        require(equivalent(actual,value['after']),'Quarantined workflow identity or readback differs')
        observed=catalogue(observe_current(value['repository']))
        expected=[copy.deepcopy(actual) if row['id']==actual['id'] else row for row in value['catalogue']]
        require(canonical(observed)==canonical(catalogue(expected)),
                'Unowned workflow catalogue changed during quarantine')
        boundary()
    except BaseException:
        retain({'state':'unknown','sha256':claimed,'retry_allowed':False})
        raise
    retain({'state':'observed','sha256':claimed,'after':copy.deepcopy(actual)})
    return actual
