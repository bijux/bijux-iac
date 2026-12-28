"""Retain protected-environment custody while GitLab CI is unavailable."""
from __future__ import annotations
import copy
import hashlib
from scripts.governance.transition.gitlab.custody import PROJECTS, canonical, require

CI_FIELDS=('builds_access_level','jobs_enabled','shared_runners_enabled',
           'group_runners_enabled','auto_devops_enabled')
ENVIRONMENTS={88948041:{'publication'},88949971:{'publication','publication-control'}}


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
