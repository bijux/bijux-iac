"""Independently account for every required context and its latest native producer."""
from scripts.standards.source import commit_id,require


def observe(api,head,required,producers):
    commit_id(head)
    require(isinstance(required,list) and required and len(required)==len(set(required))
        and isinstance(producers,dict) and set(producers)==set(required),
        'Every required context needs a separately verified producer binding')
    first=api.pages('/commits/'+head+'/check-runs','check_runs')
    runs={};catalogues={};result=[]
    for context in required:
        declared=producers[context]
        require(isinstance(declared,dict) and declared.get('origin_status')=='verified'
            and declared.get('closure_status')=='verified','A context has no maintained verified producer origin')
        rows=[row for row in first['check_runs'] if row.get('name')==context]
        require(rows,'Required check context is unavailable')
        row=max(rows,key=lambda value:value['id'])
        require(row.get('app',{}).get('id')==15368 and row.get('app',{}).get('slug')=='github-actions'
            and row.get('head_sha')==head and row.get('status')=='completed' and row.get('conclusion')=='success',
            'Newest required context is unsuccessful or belongs to another producer')
        run_id=declared.get('run_id');workflow=declared.get('workflow_id')
        require(type(run_id) is int and run_id>0 and type(workflow) is int and workflow>0,
            'Exact independently verified run and workflow identities are required')
        if run_id not in runs:runs[run_id]=api.snapshot(run_id)
        frame=runs[run_id];run=frame['run']
        require(run.get('run_attempt')==declared.get('attempt') and run.get('workflow_id')==workflow
            and run.get('head_sha')==head and run.get('path')==declared.get('path')
            and run.get('event')==declared.get('event') and run.get('status')=='completed'
            and run.get('conclusion')=='success' and row.get('check_suite',{}).get('id')==run.get('check_suite_id'),
            'Current run attempt workflow or complete status differs from verified origin')
        jobs=[job for job in frame['jobs']['jobs'] if job.get('name')==context]
        require(len(jobs)==1 and jobs[0].get('check_run_url')==row.get('url')
            and jobs[0].get('run_attempt')==run['run_attempt'] and jobs[0].get('run_id')==run_id
            and jobs[0].get('status')=='completed' and jobs[0].get('conclusion')=='success',
            'Latest check is not the actual successful producer attempt member')
        if workflow not in catalogues:
            catalogues[workflow]=api.pages('/actions/workflows/'+str(workflow)+'/runs','workflow_runs')
        candidates=[item for item in catalogues[workflow]['workflow_runs'] if item.get('head_sha')==head
            and item.get('event')==run['event'] and item.get('head_branch')==run.get('head_branch')]
        require(candidates and max(candidates,key=lambda item:(item['run_number'],item['id']))['id']==run_id,
            'A newer producer execution supersedes this context, including failed retries')
        result.append({'context':context,'check_id':row['id'],'run_id':run_id,'attempt':run['run_attempt'],
            'workflow_id':workflow,'workflow_path':run['path'],'event':run['event'],'job_id':jobs[0]['id']})
    require(api.pages('/commits/'+head+'/check-runs','check_runs')==first,'Complete check census changed during qualification')
    for workflow,catalogue in catalogues.items():
        require(api.pages('/actions/workflows/'+str(workflow)+'/runs','workflow_runs')==catalogue,
            'Complete producer census changed before final admission, including blocked future checks')
    for run_id,frame in runs.items():
        require(api.request('/actions/runs/'+str(run_id))==frame['run'],'Required producer attempt changed during qualification')
    return {'status':'verified','head':head,'required_contexts':result,'total_checks':first['total_count']}
