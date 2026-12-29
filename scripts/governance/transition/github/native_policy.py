"""Install or remove prospective native checks behind the surviving global fence."""
from __future__ import annotations
import copy
import hashlib

from scripts.governance.transition.github.admission import TARGETS,canonical,image,require
from scripts.governance.transition.requests import digest,revision
from scripts.inventory.foundation_transition import contracts,canonical as contract_bytes

NAME='bijux native validation'


def contract(repository):
    name=repository.removeprefix('bijux/')
    pin,owners=contracts();revision(pin)
    require(name in owners,'Native admission requires a declared foundation')
    value=owners[name];identity=value['identities']['github']
    defaults={2:'gitlab-owned',3:'github-owned'}
    require(type(value.get('schema')) is int and value['schema'] in defaults
            and value.get('default_profile')==defaults[value['schema']]
            and identity['path']==repository and identity['id']==TARGETS[repository],
            'Accepted versioned native contract is unavailable')
    stage=value['profiles']['github-validation'];owned=value['profiles']['github-owned']
    require(all(stage[key]=='none' for key in ('development_owner','integration_writer','publication_writer'))
            and stage['github_execution']=='read-only' and stage['required_contexts']==[]
            and stage['canonical_gitlab_execution']==stage['personal_gitlab_execution']=='prohibited',
            'Validation must retain the zero-writer execution boundary')
    bindings=value['producer_bindings'];contexts=owned['required_contexts']
    require(bindings['repository']==repository and bindings['repository_id']==identity['id']
            and bindings['owner_id']==222414480 and bindings['app_id']==15368
            and bindings['writer_grants'] is False and bindings['qualification']=='unverified'
            and isinstance(contexts,list) and len(contexts)==(6 if name=='bijux-std' else 10)
            and len(contexts)==len(set(contexts)) and all(isinstance(item,str) and item for item in contexts)
            and contexts==stage['candidate_contexts'],
            'Source declaration cannot manufacture qualified native authority')
    return {'standard':pin,'contract_sha256':hashlib.sha256(contract_bytes(value)).hexdigest(),
            'contexts':copy.deepcopy(contexts),'app_id':15368,'declaration':copy.deepcopy(value)}


def history_image(repository,value):
    image(value,repository)
    require(value['bypass_actors']==[] and value['rules']==[{'type':'deletion'},{'type':'non_fast_forward'}],
            'Independent retained history guard differs')


def frozen_image(repository,value):
    image(value,repository)
    require(value['bypass_actors']==[] and value['rules']==[{'type':'update'}],
            'Prospective native policy requires the surviving zero-bypass global fence')


def body(repository,retained,declared):
    image(retained,repository)
    require(len(retained['rules'])==3 and {row.get('type') for row in retained['rules']}=={
        'update','pull_request','required_status_checks'},'Retained full legacy PR parameters required')
    rows={row['type']:row for row in retained['rules']}
    checks=copy.deepcopy(rows['required_status_checks'])
    require(isinstance(checks.get('parameters'),dict)
            and checks['parameters'].get('strict_required_status_checks_policy') is True
            and checks['parameters'].get('do_not_enforce_on_create') is False,
            'Strict retained status-check admission required')
    checks['parameters']['required_status_checks']=[{'context':name,'integration_id':declared['app_id']}
                                                  for name in declared['contexts']]
    return {'name':NAME,'target':'branch','enforcement':'active','bypass_actors':[],
            'conditions':copy.deepcopy(retained['conditions']),
            'rules':[copy.deepcopy(rows['pull_request']),checks]}


def population(rows):
    require(isinstance(rows,list) and all(isinstance(row,dict) and type(row.get('id')) is int
        and row['id']>0 for row in rows) and len({row['id'] for row in rows})==len(rows),
        'Complete independent ruleset population required')
    return sorted(copy.deepcopy(rows),key=lambda row:row['id'])


def plan(repository,repository_id,source_revision,retained,frozen,history,rows,*,remove=None):
    require(repository in TARGETS and type(repository_id) is int and TARGETS[repository]==repository_id,
            'Unadmitted prospective native-policy repository')
    revision(source_revision);declared=contract(repository)
    frozen_image(repository,frozen);history_image(repository,history)
    require(frozen['id']==retained['id'] and frozen['id']!=history['id'],
            'Surviving legacy and independent history identities required')
    catalogue=population(rows);expected=body(repository,retained,declared)
    require(next((row for row in catalogue if row['id']==frozen['id']),None)==frozen
            and next((row for row in catalogue if row['id']==history['id']),None)==history,
            'Full ruleset census differs from the retained global/history fences')
    existing=[row for row in catalogue if row.get('name')==NAME]
    if remove is None:
        require(not existing,'Prospective native policy already exists; never retry creation')
        operation='install-native-policy';method='POST';endpoint='repos/'+repository+'/rulesets'
    else:
        require(len(existing)==1 and existing[0]==remove,'Exact retained prospective policy required')
        created_image(repository,remove,expected)
        require(remove['id'] not in {frozen['id'],history['id']},'Native policy cannot alias retained fences')
        operation='remove-prospective-native-policy';method='DELETE'
        endpoint='repos/'+repository+'/rulesets/'+str(remove['id'])
    value={'provider':'github','operation':operation,'repository':repository,'repository_id':repository_id,
           'source_revision':source_revision,'retained':copy.deepcopy(retained),'frozen':copy.deepcopy(frozen),
           'history':copy.deepcopy(history),'catalogue':catalogue,'native':copy.deepcopy(remove),
           'declared':declared,'expected':expected,'method':method,'endpoint':endpoint,
           'body':expected if remove is None else {}}
    return {**value,'sha256':digest(value)}


def created_image(repository,value,expected):
    image(value,repository)
    require(all(canonical(value.get(key))==canonical(wanted) for key,wanted in expected.items()),
            'Prospective policy changed owned parameters or bypass grants')


def execute(proposal,*,read,write,observe_current,admit,claim,retain):
    require(callable(observe_current),'Independent complete ruleset observer required')
    value=copy.deepcopy(proposal);claimed=value.pop('sha256',None)
    require(claimed==digest(value),'Prospective native-policy descriptor changed')
    regenerated=plan(value['repository'],value['repository_id'],value['source_revision'],
        value['retained'],value['frozen'],value['history'],value['catalogue'],remove=value['native'])
    require(regenerated==proposal,'Prospective policy differs from its accepted owning contract')
    prefix='repos/'+value['repository']
    def boundary():
        require(read(prefix+'/actions/permissions').get('enabled') is False,
                'Prospective installation or recovery requires execution disabled')
        require(read(prefix+'/git/ref/heads/main').get('object',{}).get('sha')==value['source_revision'],
                'Prospective policy cannot cross a GitHub history change')
    def unchanged():
        boundary()
        require(population(observe_current(value['repository']))==value['catalogue'],
                'Complete ruleset catalogue changed before operation')
    unchanged();require(admit(copy.deepcopy(proposal)) is True,'Independent operator admission unavailable')
    unchanged();require(claim(copy.deepcopy(proposal)) is True,'Exclusive prospective policy intent unavailable')
    retain({'state':'intent','descriptor':copy.deepcopy(proposal)})
    try:
        response=write(value['method'],value['endpoint'],copy.deepcopy(value['body']))
        if value['operation']=='install-native-policy':
            require(isinstance(response,dict) and type(response.get('id')) is int and response['id']>0
                and response['id'] not in {row['id'] for row in value['catalogue']},
                'New policy identity is uncertain; creation must not be replayed')
            after=read(prefix+'/rulesets/'+str(response['id']));created_image(value['repository'],after,value['expected'])
            expected=population([*value['catalogue'],after])
        else:
            after={'removed_id':value['native']['id'],'remaining_fences':[value['frozen']['id'],value['history']['id']]}
            expected=[row for row in value['catalogue'] if row['id']!=value['native']['id']]
        require(population(observe_current(value['repository']))==expected,
                'Complete prospective policy readback or retained fences differ')
        boundary()
    except BaseException:
        retain({'state':'unknown','sha256':claimed,'retry_allowed':False});raise
    retain({'state':'observed','sha256':claimed,'after':copy.deepcopy(after)})
    return after
