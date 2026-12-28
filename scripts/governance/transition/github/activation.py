"""Retire only frozen legacy admission behind genuinely qualified native protection."""
from __future__ import annotations
import copy
from scripts.governance.transition.github.admission import TARGETS,require,image
from scripts.governance.transition.github import native_policy
from scripts.governance.transition.qualification.verification import Capability
from scripts.governance.transition.requests import digest,revision

OPERATION='retire-legacy-admission'


def plan(repository,repository_id,source_revision,retained,frozen,history,native,rows,*,qualification):
    require(repository in {'bijux/bijux-std','bijux/bijux-iac'} and type(repository_id) is int
            and TARGETS[repository]==repository_id,'Only the actual production foundation may activate')
    require(isinstance(qualification,Capability),'Fresh maintained production proof capability required')
    proof=qualification.summary()
    require(proof.get('repository')==repository and proof.get('repository_id')==repository_id
            and proof.get('current_production_proof') is True and proof.get('writer_grants') is False,
            'Production qualification cannot substitute another namespace or grant')
    revision(source_revision)
    require(proof.get('accepted_main')==source_revision,'Manual production qualification belongs to another current main')
    image(retained,repository)
    native_policy.frozen_image(repository,frozen);native_policy.history_image(repository,history)
    require(frozen['id']==retained['id'] and len({frozen['id'],history['id'],native['id']})==3,
            'Positive distinct retained legacy, native and history identities required')
    declared=native_policy.contract(repository)
    native_policy.created_image(repository,native,native_policy.body(repository,retained,declared))
    catalogue=native_policy.population(rows)
    require(all(next((row for row in catalogue if row['id']==value['id']),None)==value
                for value in (frozen,history,native)),
            'Complete current catalogue does not retain all three admitted identities')
    require(proof.get('required_contexts')==declared['contexts'],
            'Production proof does not cover every effective prospective required context')
    value={'provider':'github','operation':OPERATION,'repository':repository,'repository_id':repository_id,
        'source_revision':source_revision,'retained':copy.deepcopy(retained),'before':copy.deepcopy(frozen),
        'history':copy.deepcopy(history),'native':copy.deepcopy(native),'catalogue':catalogue,
        'qualification':proof,'method':'DELETE','endpoint':'repos/'+repository+'/rulesets/'+str(frozen['id']),
        'body':{},'after':{'removed_id':frozen['id'],'native_id':native['id'],'history_id':history['id']}}
    return {**value,'sha256':digest(value)}


def execute(proposal,*,qualification,read,write,observe_current,admit,claim,retain):
    value=copy.deepcopy(proposal);claimed=value.pop('sha256',None)
    require(claimed==digest(value) and plan(value['repository'],value['repository_id'],value['source_revision'],
        value['retained'],value['before'],value['history'],value['native'],value['catalogue'],
        qualification=qualification)==proposal,'Exact retained native activation descriptor required')
    def unchanged():
        require(read('repos/'+value['repository']+'/git/ref/heads/main').get('object',{}).get('sha')
                ==value['source_revision'],'Accepted source changed before legacy retirement')
        require(native_policy.population(observe_current(value['repository']))==value['catalogue'],
                'Complete native, history or legacy catalogue changed before retirement')
    unchanged();require(admit(copy.deepcopy(proposal)) is True,'Genuine current external activation decision required')
    unchanged();require(claim(copy.deepcopy(proposal)) is True,'Durable exclusive activation custody required')
    retain({'state':'intent','descriptor':copy.deepcopy(proposal)})
    try:
        # The controller's post-broker guard reobserves complete sources, roles,
        # native proof and consent immediately before this one DELETE.
        write('DELETE',value['endpoint'],{})
        expected=[row for row in value['catalogue'] if row['id']!=value['before']['id']]
        require(native_policy.population(observe_current(value['repository']))==expected,
                'Legacy retirement changed another policy or lost native/history protection')
        require(read('repos/'+value['repository']+'/git/ref/heads/main').get('object',{}).get('sha')
                ==value['source_revision'],'GitHub source changed during legacy retirement')
    except BaseException:
        retain({'state':'unknown','sha256':claimed,'retry_allowed':False});raise
    retain({'state':'observed','sha256':claimed,'after':copy.deepcopy(value['after'])})
    return copy.deepcopy(value['after'])
