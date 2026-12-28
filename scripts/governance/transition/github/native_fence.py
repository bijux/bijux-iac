"""Freeze a retained native policy without resurrecting legacy admission or history."""
from __future__ import annotations
import copy

from scripts.governance.transition.github.admission import TARGETS,canonical,equivalent,image,require
from scripts.governance.transition.github.native_policy import history_image,population
from scripts.governance.transition.requests import digest,revision


def plan(repository,repository_id,source_revision,before,history,rows,*,retained_native_id,retired_legacy_id):
    require(repository in TARGETS and type(repository_id) is int and TARGETS[repository]==repository_id,
            'Unadmitted native freeze repository')
    revision(source_revision);image(before,repository);history_image(repository,history)
    require(type(retained_native_id) is int and type(retired_legacy_id) is int
            and before['id']==retained_native_id and len({before['id'],history['id'],retired_legacy_id})==3,
            'Observed native policy cannot alias retired admission or independent history')
    catalogue=population(rows)
    require(not any(row['id']==retired_legacy_id for row in catalogue)
            and next((row for row in catalogue if row['id']==before['id']),None)==before
            and next((row for row in catalogue if row['id']==history['id']),None)==history,
            'Native freeze requires the complete actual post-transfer ruleset population')
    require(len(before['rules'])==2 and {row.get('type') for row in before['rules']}=={
            'pull_request','required_status_checks'},'Only the retained live native policy may freeze')
    after={**copy.deepcopy(before),'bypass_actors':[],'rules':[{'type':'update'}]}
    value={'provider':'github','operation':'freeze-native-policy','repository':repository,
           'repository_id':repository_id,'source_revision':source_revision,'before':copy.deepcopy(before),
           'after':after,'history':copy.deepcopy(history),'catalogue':catalogue,
           'retained_native_id':retained_native_id,'retired_legacy_id':retired_legacy_id,
           'endpoint':'repos/'+repository+'/rulesets/'+str(before['id']),
           'body':{'bypass_actors':[],'rules':[{'type':'update'}]}}
    return {**value,'sha256':digest(value)}


def execute(proposal,*,read,put,observe_current,admit,claim,retain):
    require(callable(observe_current),'Complete independent post-transfer ruleset observer required')
    value=copy.deepcopy(proposal);claimed=value.pop('sha256',None)
    require(claimed==digest(value) and plan(value['repository'],value['repository_id'],
            value['source_revision'],value['before'],value['history'],value['catalogue'],
            retained_native_id=value['retained_native_id'],retired_legacy_id=value['retired_legacy_id'])==proposal,
            'Native freeze descriptor changed')
    prefix='repos/'+value['repository']
    def unchanged():
        require(read(prefix+'/git/ref/heads/main').get('object',{}).get('sha')==value['source_revision'],
                'Current GitHub history advanced during native freeze')
        require(population(observe_current(value['repository']))==value['catalogue'],
                'Native policy, retired admission or independent history changed')
    unchanged();require(admit(copy.deepcopy(proposal)) is True,'Independent current operator admission unavailable')
    unchanged();require(claim(copy.deepcopy(proposal)) is True,'Durable exclusive native freeze intent unavailable')
    retain({'state':'intent','descriptor':copy.deepcopy(proposal)})
    try:
        put(value['endpoint'],copy.deepcopy(value['body']))
        actual=read(value['endpoint'])
        require(equivalent(actual,value['after']),'Complete retained native freeze readback differs')
        expected=[copy.deepcopy(actual) if row['id']==actual['id'] else row for row in value['catalogue']]
        require(population(observe_current(value['repository']))==population(expected),
                'Native freeze changed another policy or resurrected retired admission')
        require(read(prefix+'/git/ref/heads/main').get('object',{}).get('sha')==value['source_revision'],
                'GitHub-only history changed during protected freeze')
    except BaseException:
        retain({'state':'unknown','sha256':claimed,'retry_allowed':False});raise
    retain({'state':'observed','sha256':claimed,'after':copy.deepcopy(actual)})
    return actual
