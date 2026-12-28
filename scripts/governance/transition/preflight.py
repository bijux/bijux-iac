"""Read actual source and writer surfaces; unavailable evidence blocks a request."""
from __future__ import annotations
import copy
import re

from scripts.governance.transition.providers import TARGETS, ACTORS, TransportError
from scripts.governance.transition.gitlab.custody import PROJECTS
from scripts.governance.transition.gitlab.runtime import project_view, environment_view, ACTIVE_PIPELINES
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.requests import revision

GITHUB_ACTIVE=('queued','in_progress','waiting','requested','pending')
GITLAB_ACTIVE=tuple(sorted(ACTIVE_PIPELINES))


def effective_identity(row):
    require(type(row.get('ruleset_id')) is int and row['ruleset_id']>0
            and isinstance(row.get('type'),str) and row['type'],
            'Effective rule source identity is unavailable')
    return str(row['ruleset_id'])+':'+row['type']


def broker_view(broker):
    pins=broker.pins
    require(isinstance(pins,dict) and set(pins)==set(ACTORS),'Complete actual operator transport pins required')
    result={}
    for provider,pin in pins.items():
        require(isinstance(pin,dict) and set(pin)=={'path','sha256','version'}
                and isinstance(pin['sha256'],str) and re.fullmatch('[a-f0-9]{64}',pin['sha256'])
                and isinstance(pin['version'],str) and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',pin['version']),
                'Actual operator transport identity is unavailable')
        result[provider]={'sha256':pin['sha256'],'version':pin['version']}
    return result


def capture(census, repository):
    require(repository in TARGETS,'Unadmitted preflight repository')
    unavailable=[]

    def observe(provider,path,*,collection=False,member=None,identity='id',required=True):
        try:
            return (census.pages(provider,path,member=member,identity=identity)
                    if collection else census.read(provider,path))
        except TransportError as error:
            if required:
                unavailable.append({'provider':provider,'path':path,'status':error.status,
                                    'reason':'authenticated read unavailable'})
            return {'status':'unavailable','http_status':error.status}

    operator={}
    for provider,(identifier,login) in ACTORS.items():
        actor=observe(provider,'user')
        require(isinstance(actor,dict) and type(actor.get('id')) is int
                and actor['id']==identifier
                and actor.get('login' if provider=='github' else 'username')==login,
                'Authenticated preflight operator changed or is unavailable')
        operator[provider]={'id':identifier,'login':login}
    sources={name:{} for name in ('bijux/bijux-std','bijux/bijux-iac')}
    for name in sources:
        metadata=observe('github','repos/'+name)
        require(isinstance(metadata,dict) and type(metadata.get('id')) is int
                and metadata['id']==TARGETS[name] and metadata.get('full_name')==name
                and metadata.get('default_branch')=='main'
                and metadata.get('owner',{}).get('id')==222414480,
                'Foundation source namespace was replaced or is unavailable')
        value=observe('github','repos/'+name+'/git/ref/heads/main')
        selected=value.get('object',{}).get('sha') if isinstance(value,dict) else None
        revision(selected);sources[name]['github']=selected
    projects={}
    for identifier,spec in PROJECTS.items():
        prefix='projects/'+str(identifier)
        project=project_view(observe('gitlab',prefix),identifier)
        branch=observe('gitlab',prefix+'/repository/branches/main')
        selected=branch.get('commit',{}).get('id') if isinstance(branch,dict) else None
        revision(selected);sources[spec['repository']][spec['kind']]=selected
        if spec['repository']!=repository:continue
        # Never persist incidental runner tokens, import credentials or other
        # unrelated project metadata returned by GitLab's project endpoint.
        current={'project':project,
                 'branches':observe('gitlab',prefix+'/protected_branches',collection=True,identity='name'),
                 'deploy_keys':observe('gitlab',prefix+'/deploy_keys',collection=True),
                 'members':observe('gitlab',prefix+'/members/all',collection=True)}
        if project['builds_access_level']=='disabled':
            current['execution']={'status':'runtime-disabled','environment':'unavailable',
                                  'queues':'unavailable','schedules':'unavailable'}
        else:
            environments=observe('gitlab',prefix+'/protected_environments',collection=True,identity='name')
            current['environments']=(environment_view(identifier,environments)
                if isinstance(environments,list) else environments)
            current['pipelines']={status:observe('gitlab',prefix+'/pipelines?status='+status,
                collection=True) for status in GITLAB_ACTIVE}
            current['schedules']=observe('gitlab',prefix+'/pipeline_schedules',collection=True)
        projects[str(identifier)]=current
    prefix='repos/'+repository
    metadata=observe('github',prefix)
    require(isinstance(metadata,dict) and type(metadata.get('id')) is int
            and metadata['id']==TARGETS[repository] and metadata.get('full_name')==repository
            and metadata.get('default_branch')=='main'
            and metadata.get('owner',{}).get('id')==222414480,
            'Governed GitHub identity changed or is unavailable')
    listing=observe('github',prefix+'/rulesets?includes_parents=true',collection=True)
    rulesets=[]
    if isinstance(listing,list):
        for rule in listing:
            if rule.get('source_type')!='Repository' or rule.get('source')!=repository:
                unavailable.append({'provider':'github','path':prefix+'/rulesets',
                                    'status':None,'reason':'inherited rule requires independent retained custody'})
                rulesets.append(copy.deepcopy(rule))
            else:rulesets.append(observe('github',prefix+'/rulesets/'+str(rule['id'])))
    else:rulesets=listing
    from scripts.governance.transition.github.events import observe as event_policies
    try: policies=event_policies(census,repository)
    except TransportError as error:
        policies={'status':'unavailable','http_status':error.status}
    github={'repository':{'id':metadata['id'],'full_name':metadata['full_name'],
                         'owner_id':222414480,'default_branch':'main'},
            'rulesets':rulesets,'action_policies':policies,
            'effective_rules':observe('github',prefix+'/rules/branches/main',collection=True,identity=effective_identity),
            'actions':observe('github',prefix+'/actions/permissions'),
            'workflow_permissions':observe('github',prefix+'/actions/permissions/workflow'),
            'workflows':observe('github',prefix+'/actions/workflows',collection=True,member='workflows'),
            'collaborators':observe('github',prefix+'/collaborators',collection=True),
            'deploy_keys':observe('github',prefix+'/keys',collection=True),
            'installation':{'scope':'authenticated-app-only','population_authority':False,
                            'unknown_app_grants':True,
                            'observation':observe('github',prefix+'/installation',required=False)},
            'pull_requests':observe('github',prefix+'/pulls?state=open',collection=True),
            'runs':{status:observe('github',prefix+'/actions/runs?status='+status,
                collection=True,member='workflow_runs') for status in GITHUB_ACTIVE}}
    # This is a read census, not an assertion that all observed grants are safe.
    # Operation factories still enforce writer exclusion and allowed deltas.
    return {'repository':repository,'operator':operator,'operator_transport':broker_view(census.broker),'sources':sources,
            'github':github,'gitlab':projects,'unavailable':unavailable,
            'application_ready':False,'claim':'read-only before-image; no operator decision'}


def observe(census,repository,*,validation_source=False,execution_disable_only=False,
            operator_root=None,retained_request=None,source_parser=None):
    require(source_parser is None or validation_source,'Explicit production parser requires source inspection')
    if validation_source:
        value=capture(census,repository)
        from scripts.governance.transition.github.validation_source import observe as source
        if source_parser is None:inspected=source(repository,value['sources'][repository]['github'])
        else:
            source_parser.bind(value)
            inspected=source(repository,value['sources'][repository]['github'],parser=source_parser)
            inspected['parser_policy_sha256']=source_parser.sha256
        require(capture(census,repository)==value,
            'Source or governed custody changed during workflow inspection')
        if source_parser is not None:source_parser.bind(value)
        value['validation_source']=inspected
    else:value=census.stable(lambda reader:capture(reader,repository))
    if not validation_source and execution_disable_only:
        value['validation_source']={'status':'not-required-for-execution-disable'}
    require((operator_root is None)==(retained_request is None),
            'Historical custody requires its explicit operator root and original request digest')
    if repository not in {'bijux/bijux-std','bijux/bijux-iac'}:
        from scripts.governance.transition.isolated.observation import observe as isolated
        value['isolated']=isolated(census,repository)
        require(capture(census,repository)=={key:item for key,item in value.items() if key not in {'isolated','validation_source'}},
                'Governed source or roles changed during isolated observation')
    if retained_request is not None:
        if repository in {'bijux/bijux-std','bijux/bijux-iac'}:
            from scripts.governance.transition.recovery_custody import observe as historical
        else:
            from scripts.governance.transition.rehearsal import retained as historical
        value['retained_custody']=historical(operator_root,retained_request,repository,operator=value['operator'])
    return value
