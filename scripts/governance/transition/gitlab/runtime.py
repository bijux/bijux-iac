"""Retain protected-environment custody while GitLab CI is unavailable."""
from __future__ import annotations
import copy
import hashlib
from scripts.governance.transition.gitlab.custody import PROJECTS, canonical, require

CI_FIELDS=('builds_access_level','jobs_enabled','shared_runners_enabled',
           'group_runners_enabled','auto_devops_enabled')
ENVIRONMENTS={88948041:{'publication'},88949971:{'publication','publication-control'}}
ACTIVE_PIPELINES={'created','waiting_for_resource','preparing','pending','running','canceling','manual','scheduled'}


def project_view(project, project_id):
    require(type(project_id) is int and project_id in PROJECTS,'Unadmitted CI custody project')
    fields={'id','path_with_namespace','default_branch',*CI_FIELDS}
    require(isinstance(project,dict) and fields<=set(project), 'Complete governed project runtime required')
    require(type(project['id']) is int and project['id']==project_id
            and project['path_with_namespace']==PROJECTS[project_id]['path']
            and project['default_branch']=='main','CI custody project identity differs')
    require(isinstance(project['builds_access_level'],str)
            and project['builds_access_level'] in {'enabled','private','disabled'}
            and all(type(project[key]) is bool for key in CI_FIELDS[1:])
            and project['jobs_enabled']==(project['builds_access_level']!='disabled'),
            'Project CI runtime fields are missing or contradictory')
    # Project GETs may contain incidental credentials; retain only governed fields.
    return {key:copy.deepcopy(project[key]) for key in sorted(fields)}


def environment_view(project_id, environments):
    require(type(project_id) is int and project_id in ENVIRONMENTS and isinstance(environments,list)
            and all(isinstance(row,dict) for row in environments)
            and len(environments)==len(ENVIRONMENTS[project_id])
            and {row.get('name') for row in environments}==ENVIRONMENTS[project_id],
            'Complete declared protected-environment population required')
    for row in environments:
        require(set(row)=={'name','deploy_access_levels','approval_rules','required_approval_count'}
                and isinstance(row['approval_rules'],list)
                and type(row['required_approval_count']) is int and row['required_approval_count']>=0,
                'Protected-environment shape is unavailable or unsupported')
        grants=row['deploy_access_levels']
        require(isinstance(grants,list) and grants
                and all(isinstance(grant,dict) for grant in grants)
                and all(type(grant.get('id')) is int and grant['id']>0 for grant in grants)
                and len({grant['id'] for grant in grants})==len(grants),
                'Retained deploy-grant identity population is unavailable')
        for grant in grants:
            require({'user_id','group_id','access_level'}<=set(grant)
                    and type(grant['access_level']) is int and grant['access_level'] in {30,40,60}
                    and grant['user_id'] is None and grant['group_id'] is None
                    and ('group_inheritance_type' not in grant or
                         type(grant['group_inheritance_type']) is int and grant['group_inheritance_type']==0),
                    'Unsupported or hidden protected deployment capability')
    return sorted(copy.deepcopy(environments),key=lambda row:row['name'])


def retain_environments(project_id, project, environments):
    before=project_view(project,project_id)
    require(before['builds_access_level']!='disabled',
            'Fresh environment custody must precede CI disable')
    value={'schema':1,'project':before,'environments':environment_view(project_id,environments),
           'claim':'retained-before-runtime-disable','application_ready':False}
    return {**value,'sha256':hashlib.sha256(canonical(value)).hexdigest()}


def closed_custody(project_id, project, *, retained=None):
    current=project_view(project,project_id)
    require(current['builds_access_level']=='disabled'
            and all(current[key] is False for key in CI_FIELDS[1:]),
            'CI runtime or an execution path remains enabled')
    if retained is None:
        require(PROJECTS[project_id]['kind']=='personal',
                'Canonical runtime custody requires its retained pre-disable environment image')
    else:
        require(isinstance(retained,dict) and set(retained)=={
            'schema','project','environments','claim','application_ready','sha256'},
            'Complete retained environment observation is unavailable')
        expected=retain_environments(project_id,retained['project'],retained['environments'])
        require(canonical(expected)==canonical(retained),'Retained environment observation changed')
    return {'project':current,'runtime':'closed',
            'environment':{'status':'unavailable','reason':'no fresh environment evidence while CI is disabled',
                           'retained':copy.deepcopy(retained)},
            'claim':'runtime-fence-readback','application_ready':False}


def quiet_queue(value):
    require(isinstance(value,dict) and set(value)=={'pipelines','schedules'}
            and isinstance(value['pipelines'],dict) and set(value['pipelines'])==ACTIVE_PIPELINES
            and all(isinstance(rows,list) and not rows for rows in value['pipelines'].values())
            and isinstance(value['schedules'],list)
            and all(isinstance(row,dict) and row.get('active') is False
                    for row in value['schedules']),
            'Complete drained pipeline census and inactive schedules required')
    return copy.deepcopy(value)


def plan(project_id, project, *, environments=None, queue=None, restore=None, restored_queue=None):
    require(project_id in ENVIRONMENTS,'Only canonical runtime custody may change')
    before=project_view(project,project_id)
    if restore is None:
        require(restored_queue is None,'Fence cannot assert a hidden recovery queue')
        retained=retain_environments(project_id,before,environments)
        quiet_queue(queue)
        after={**before,'builds_access_level':'disabled',
               **{field:False for field in CI_FIELDS[1:]}}
        operation='fence-ci-runtime'
    else:
        closed_custody(project_id,before,retained=restore)
        require(environments is None and queue is None,
                'Disabled CI cannot supply fresh environment or queue observations')
        retained=copy.deepcopy(restore);after=copy.deepcopy(restore['project'])
        quiet_queue(restored_queue)
        operation='restore-ci-runtime'
    value={'provider':'gitlab','operation':operation,'repository':PROJECTS[project_id]['repository'],
           'project_id':project_id,'before':before,'after':after,'retained':retained,
           'queue':copy.deepcopy(queue),'restored_queue':copy.deepcopy(restored_queue),
           'endpoint':'projects/'+str(project_id),
           'method':'PUT','body':{field:after[field] for field in CI_FIELDS}}
    return {**value,'sha256':hashlib.sha256(canonical(value)).hexdigest()}


def observe(census,project_id):
    prefix='projects/'+str(project_id)
    current=project_view(census.read('gitlab',prefix),project_id)
    if current['builds_access_level']=='disabled':
        return {'project':current,'environments':None,'queue':None}
    return {'project':current,
            'environments':environment_view(project_id,census.pages('gitlab',prefix+'/protected_environments',identity='name')),
            'queue':{'pipelines':{status:census.pages('gitlab',prefix+'/pipelines?status='+status)
                                 for status in sorted(ACTIVE_PIPELINES)},
                     'schedules':census.pages('gitlab',prefix+'/pipeline_schedules')}}


def execute(proposal,*,read,write,observe_current,admit,claim,retain):
    require(callable(observe_current),'Independent complete runtime observer required')
    value=copy.deepcopy(proposal);claimed=value.pop('sha256',None)
    require(claimed==hashlib.sha256(canonical(value)).hexdigest(),'Runtime descriptor changed')
    recovering=value['operation']=='restore-ci-runtime'
    regenerated=plan(value['project_id'],value['before'],
                     environments=None if recovering else value['retained']['environments'],
                     queue=value['queue'],restore=value['retained'] if recovering else None,
                     restored_queue=value['restored_queue'])
    require(canonical(regenerated)==canonical(proposal),'Runtime descriptor exceeds its owned delta')

    def unchanged():
        current=observe_current(value['project_id'])
        require(isinstance(current,dict) and set(current)=={'project','environments','queue'}
                and canonical(current['project'])==canonical(value['before']),
                'Fresh project runtime before-image changed')
        if recovering:
            require(current['environments'] is None and current['queue'] is None,
                    'Disabled runtime observations cannot be inferred empty')
        else:
            require(canonical(current['environments'])==canonical(value['retained']['environments'])
                    and canonical(quiet_queue(current['queue']))==canonical(value['queue']),
                    'Retained environment or drained queue changed')
    unchanged()
    require(admit(copy.deepcopy(proposal)) is True,'Independent operator admission unavailable')
    unchanged()
    require(claim(copy.deepcopy(proposal)) is True,'Durable exclusive runtime intent unavailable')
    retain({'state':'intent','descriptor':copy.deepcopy(proposal)})
    try:
        write(value['method'],value['endpoint'],copy.deepcopy(value['body']))
        actual=project_view(read(value['endpoint']),value['project_id'])
        require(canonical(actual)==canonical(value['after']),'Project runtime readback differs')
        if recovering:
            fresh=observe_current(value['project_id'])
            require(canonical(fresh['project'])==canonical(actual)
                    and canonical(fresh['environments'])==canonical(value['retained']['environments']),
                    'Restored environment grants or identities differ')
            require(canonical(quiet_queue(fresh['queue']))==canonical(value['restored_queue']),
                    'Restored queue or schedule census differs from reviewed custody')
        else:
            closed_custody(value['project_id'],actual,retained=value['retained'])
    except BaseException:
        retain({'state':'unknown','sha256':claimed,'retry_allowed':False})
        raise
    retain({'state':'observed','sha256':claimed,'after':copy.deepcopy(actual)})
    return actual
