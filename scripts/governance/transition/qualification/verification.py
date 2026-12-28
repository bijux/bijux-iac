"""Consume actual production families under independently admitted immutable policy."""
from __future__ import annotations
import copy
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import time
import types

from scripts.governance.transition.github.admission import require
from scripts.governance.transition.github import proof_transport
from scripts.governance.transition.github.native_policy import contract
from scripts.governance.transition.qualification.parser import Parser
from scripts.governance.transition.qualification.process import Processes
from scripts.governance.transition.qualification.policy import Admitted,ROLES
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json
from scripts.standards.ci import load_ci
from scripts.validation.github import census
from scripts.validation.github.review.verification import maintained

DATA=('tests/bijux-docs/execution/browser_partitions.json',
      'tests/bijux-docs/execution/browser_ownership/registry.json',
      'tests/bijux-docs/catalogue/execution.py','tests/bijux-docs/execution/renderer_controls.py')
_TOKEN=object()


def physical(path,body):
    path=Path(path).absolute()
    require(path.is_relative_to(ROOT/'artifacts') and not any(p.is_symlink() for p in (path,*path.parents)),
            'Production proof evidence must remain ordinary repository artifacts')
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        require(path.is_file() and path.stat().st_nlink==1 and path.read_bytes()==body,
                'Previously retained immutable proof bytes differ')
    else:
        with path.open('xb') as stream:stream.write(body)
    return path


def review_module(api,checkout):
    """The maintained evaluator alone constructs these fixed read-only queries."""
    module=maintained(checkout)
    class Brokered(module.API):
        def request(self,path,query=None):
            require(self.repository==api.repository and self.requests<40
                    and time.monotonic()-self.started<60,'Bounded current review observation required')
            self.requests+=1
            if query is None:
                prefix='/repos/'+self.repository
                require(path.startswith(prefix+'/'),'Review read left the admitted repository')
                previous=api.bytes
                value=api.request(path[len(prefix):],maximum=1024*1024)
                self.bytes+=api.bytes-previous
                require(self.bytes<=16*1024*1024 and time.monotonic()-self.started<60,
                        'Current review byte/time bound exhausted')
                return value
            require(path=='/graphql' and isinstance(query,dict) and set(query)=={'query','variables'}
                    and isinstance(query['query'],str) and query['query'].startswith('query($owner:String!')
                    and 'mutation' not in query['query'] and isinstance(query['variables'],dict)
                    and query['variables'].get('owner')=='bijux'
                    and query['variables'].get('name')==self.repository.split('/')[1],
                    'Only maintained current-review census queries may use POST')
            api.read_query_posts+=1
            body=api.command(['graphql','--method','POST','--input','-'],
                payload=json.dumps(query).encode(),maximum=1024*1024)
            self.bytes+=len(body)
            require(self.bytes<=16*1024*1024 and time.monotonic()-self.started<60,
                    'Current review byte/time bound exhausted')
            return strict_json(body,max_bytes=1024*1024)
    return types.SimpleNamespace(**{**vars(module),'API':Brokered})


class Capability:
    """Only this invocation's maintained verification can construct admission."""
    def __init__(self,owner,summary,token):
        require(token is _TOKEN,'Saved status fields cannot supply current production proof')
        self._owner=owner;self._summary=copy.deepcopy(summary)
    def summary(self):return copy.deepcopy(self._summary)
    def bind_fresh(self,observed):
        self._owner.admitted.current(observed=observed)
        return self.summary()
    def source_parser(self):
        from scripts.governance.transition.qualification.session import SourceParser
        return SourceParser(self._owner.admitted,self._owner.parse)
    def fresh(self):
        self._owner.fresh()
        return self.summary()


class Proofs:
    def __init__(self,admitted,*,broker,trusted_root,runs):
        require(isinstance(admitted,Admitted),'Genuine private production policy admission required')
        self.admitted=admitted;self.value=admitted.recheck();self.policy=self.value['policy']
        self.repository=self.policy['repository'];self.broker=broker;self.modules=load_ci(ROOT)
        _,attestation,_,_,native=self.modules
        self.closure=importlib.import_module(attestation.__package__+'.closure')
        actions=sorted({row['repository'] for role in self.policy['roles'].values()
                        for row in role['closure']['nodes'] if row.get('kind')=='action'})
        self.api=proof_transport.Reader(self.repository,broker=broker,native_class=native.NativeAPI,
                                        closure=self.closure,actions=actions)
        self.source=proof_transport.Sources(self.api);self.processes=Processes(broker)
        self.parse=Parser(self.policy['parser'],execute=self.processes.parser)
        self.trust=Path(trusted_root).absolute()
        require(self.trust.resolve()==self.trust and self.trust.is_file() and self.trust.stat().st_nlink==1
            and self.trust.stat().st_size<=1024*1024
            and hashlib.sha256(self.trust.read_bytes()).hexdigest()==self.policy['trusted_root_sha256'],
            'Independently reviewed maintained signature trust root differs')
        # The maintained verifier invokes gh directly. It must resolve the same
        # already pinned ordinary CLI as the surrounding read-only broker.
        broker.check_binary('github');broker.check_environment()
        require(shutil.which('gh') is not None and Path(shutil.which('gh')).resolve()
                ==Path(broker.pins['github']['path']).resolve(),'Maintained verifier must use the pinned operator CLI')
        require(isinstance(runs,dict) and set(runs)=={'pull_request','manual'}
                and isinstance(runs['pull_request'],dict) and set(runs['pull_request'])=={'number','roles'}
                and type(runs['pull_request']['number']) is int and runs['pull_request']['number']>0
                and isinstance(runs['manual'],dict) and set(runs['manual'])=={'roles'},
                'Separate current PR and actual existing-main proof selections required')
        for mode,selection in runs.items():
            expected=ROLES[self.repository]-({'review'} if mode=='manual' else set())
            require(isinstance(selection['roles'],dict) and set(selection['roles'])==expected,
                    'Every applicable production role is required')
            for run in selection['roles'].values():
                require(isinstance(run,dict) and set(run)=={'run_id','attempt'}
                        and all(type(value) is int and value>0 for value in run.values()),
                        'Exact actual production run and attempt required')
        # Batch immutable closure bytes across roles; no mutable native frame
        # is cached here. Both actual PR contexts remain independently checked
        # again by every maintained verification and the final admission.
        self.initial_pull=self.api.request('/pulls/'+str(runs['pull_request']['number']))
        context=self.initial_pull.get('merge_commit_sha');base=self.initial_pull.get('base',{}).get('sha')
        from scripts.governance.transition.requests import revision
        revision(context);revision(base)
        immutable=[];implementations=[]
        for role in self.policy['roles'].values():
            for node in role['closure']['nodes']:
                if node.get('kind')=='root':
                    immutable.extend((node['repository'],sha,node['path']) for sha in {context,base})
                else:immutable.append((node['repository'],node['revision'],node['path']))
                for entry in node.get('implementation',{}):
                    implementations.append((node['repository'],node['revision'],
                        self.closure.implementation_path(node['path'],entry)))
        self.source.many(immutable)
        self.source.many(implementations,large=True)
        self.runs=copy.deepcopy(runs);self.commits={};self.frames={};self.decisions={};self.results={};self.bindings={}
        self.reviews=review_module(self.api,self.modules[0])

    def current(self,mode,name,frame,*,catalogues=None,observed_pull=None,observed_main=None):
        run=frame['run'];owned=self.policy['roles'][name]
        events=({'workflow_dispatch'} if mode=='manual' else
                {'pull_request_target','pull_request_review'} if name=='review' else {'pull_request'})
        require(run.get('workflow_id')==owned['workflow_id'] and run.get('path')==owned['root_path']
                and run.get('event') in events and run.get('status')=='completed' and run.get('conclusion')=='success'
                and run.get('repository',{}).get('id')==self.policy['repository_id'],
                'Actual production root event, numeric workflow or successful status differs')
        route='/actions/workflows/'+str(owned['workflow_id'])+'/runs'
        if catalogues is not None and route in catalogues:rows=catalogues[route]['workflow_runs']
        else:
            observed=self.api.pages(route,'workflow_runs');rows=observed['workflow_runs']
            if catalogues is not None:catalogues[route]=observed
        candidates=[row for row in rows if row.get('event') in events and row.get('head_sha')==run.get('head_sha')]
        require(candidates and max(candidates,key=lambda row:(row['run_number'],row['id']))['id']==run['id'],
                'A newer production role supersedes this proof, including failed or blocked executions')
        if mode=='manual':
            selected=observed_main if observed_main is not None else self.api.request('/commits/main').get('sha')
            require(run.get('head_branch')=='main' and selected==run['head_sha'],
                    'Existing-main proof is not the current accepted main')
            return run['head_sha'],'refs/heads/main'
        number=self.runs['pull_request']['number']
        pull=copy.deepcopy(observed_pull) if observed_pull is not None else self.api.request('/pulls/'+str(number))
        require(pull.get('state')=='open' and pull.get('draft') is False
                and pull.get('head',{}).get('sha')==run.get('head_sha')
                and pull.get('head',{}).get('repo',{}).get('id')==self.policy['repository_id']
                and pull.get('base',{}).get('repo',{}).get('id')==self.policy['repository_id'],
                'Fresh nondraft same-repository PR and actual head required')
        if run['event']=='pull_request_target':
            context=pull['base']['sha'];ref='refs/heads/main'
            require(self.api.request('/commits/main').get('sha')==context,'Trusted review base changed')
        else:
            context=pull.get('merge_commit_sha');ref='refs/pull/'+str(number)+'/merge'
            from scripts.governance.transition.requests import revision
            revision(context)
            if not hasattr(self,'commits'):self.commits={}
            if context not in self.commits:
                commit=self.api.request('/git/commits/'+context)
                require(commit.get('sha')==context,'Exact immutable tested Git commit is unavailable')
                self.commits[context]=copy.deepcopy(commit)
            commit=self.commits[context]
            require([row.get('sha') for row in commit.get('parents',[])]==[pull['base']['sha'],pull['head']['sha']],
                    'Signed tested merge differs from independently observed actual base and PR head')
        return context,ref

    def receive(self,mode,name,frame):
        run=frame['run'];prefix=('native-origin' if self.repository=='bijux/bijux-std' else
            'iac-origin' if name=='infrastructure' else 'iac-'+name+'-origin')
        expected=prefix+'-'+str(run['id'])+'-'+str(run['run_attempt'])
        rows=self.api.pages('/actions/runs/'+str(run['id'])+'/artifacts','artifacts')['artifacts']
        selected=[row for row in rows if row.get('name')==expected]
        require(len(selected)==1,'Exact current signed producer artifact is missing or duplicated')
        _,body=self.api.artifact(selected[0]['id'],run=run,name=expected,observed_metadata=selected[0])
        members=self.modules[3].archive_members(body,
            allowed_members={'subject.json','source-inputs.json','attestation.sigstore.json'},reserve=self.api.reserve_expansion)['files']
        path=ROOT/'artifacts/production-qualification'/self.repository.split('/')[1]/name/(str(run['id'])+'-'+str(run['run_attempt']))
        for member,data in members.items():physical(path/member,data)
        value=strict_json(members['subject.json']);sidecar=members['source-inputs.json']
        require(strict_json(sidecar)==value.get('source_inputs')
                and hashlib.sha256(sidecar).hexdigest()==value.get('source_inputs_sha256'),
                'Signed subject and complete source inventory sidecar differ')
        return path,members,value

    def complete(self,name,body,subject,frame,origin,owned,context):
        family=self.modules[2]
        if self.repository=='bijux/bijux-std':
            require(owned['config']=={},'Std roles use only accepted source-owned completion contracts')
            if name=='standards':
                data=ROOT/'artifacts/production-qualification/source-data'/context
                for path in DATA:physical(data/path,self.source(self.repository,context,path))
                owners=family.native_owners(data,include_github_policy=True)
                require(len(owners)==85 and 'policy / github' in owners,'Owning production Std85 workload family required')
                return family.completed(body,owners,frame,verified_origin=origin)
            require(name=='review' and subject.get('role')=='review-decision'
                    and subject.get('validation')=='passed' and subject.get('signer_completion')=='pending',
                    'Signed Std review lifecycle differs')
            expected={'policy / pr approval':{'frontend':False,'timeout_seconds':600},
                      owned['signer_job_name']:{'frontend':False,'timeout_seconds':300}}
            family.population(expected,frame)
            require(subject.get('native_run_id')==frame['run']['id']
                and subject.get('native_attempt')==frame['run']['run_attempt']
                and subject.get('native_head_sha')==frame['run']['head_sha']
                and subject.get('context_source')==context
                and subject.get('signer',{}).get('owner')==owned['signer_job_name']
                and subject.get('signer',{}).get('job_id')==origin.get('signer',{}).get('job_id'),
                'Signed Std review invocation or final signer differs')
            return {'origin':origin,'decision':subject.get('decision'),'signer_completion':'verified-success'}
        require(owned['config'].get('standard')==self.policy['standard'],
                'Signed IaC configuration must consume the independently admitted accepted standard')
        if name=='infrastructure':
            from scripts.validation.github.completion import completed
            require(owned['config'].get('schema')==2
                    and owned['config'].get('public_read_authentication')=='native-job-token-public-read',
                    'Explicit production native public-read mode required')
        elif name=='common':
            from scripts.validation.github.common.completion import completed
            require(owned['config'].get('execution',{}).get('mode')=='production-qualification-only',
                    'Common qualification cannot borrow isolated namespace admission')
        else:
            from scripts.validation.github.review.completion import completed
            require(owned['config'].get('execution',{}).get('mode')=='production-qualification-only',
                    'Review qualification cannot borrow isolated namespace admission')
        return completed(body,frame,origin,owned['config'],population=family.population)

    def observe(self):
        require(not self.frames,'A production capability may only be collected once per invocation')
        self.admitted.recheck()
        repository=self.api.metadata(self.repository)
        for mode,selection in self.runs.items():
            for name,selected in selection['roles'].items():
                key=(mode,name);frame=self.snapshot(selected['run_id'],repository);run=frame['run']
                require(run.get('run_attempt')==selected['attempt'],'A newer production attempt supersedes selected evidence')
                context,ref=self.current(mode,name,frame,observed_pull=self.initial_pull,
                    observed_main=self.initial_pull['base']['sha'] if mode=='manual' else None);owned=self.policy['roles'][name]
                policy={key:copy.deepcopy(value) for key,value in owned.items() if key not in {'config'}}
                policy.update(repository=self.repository,repository_id=self.policy['repository_id'],owner_id=222414480,
                    signer_repository=self.repository,signer_repository_id=self.policy['repository_id'],signer_owner_id=222414480,
                    accepted_policy_revision=self.policy['standard'],trusted_root_sha256=self.policy['trusted_root_sha256'],
                    role='existing-main' if mode=='manual' else 'review-decision' if name=='review' else 'accepted-pull-request',
                    context_source_revision=context,source_ref=ref)
                if name!='review':policy['tested_source']={'repository':self.repository,
                    'repository_id':self.policy['repository_id'],'owner_id':222414480,'revision':context}
                directory,members,subject=self.receive(mode,name,frame)
                observations=0
                def reobserve():
                    nonlocal observations
                    observations+=1
                    if observations==1:return {key:frame[key] for key in ('run','jobs','checks')}
                    require(self.current(mode,name,frame)==(context,ref),'Production source relationship changed')
                    fresh=self.refreshed(frame)
                    return {key:fresh[key] for key in ('run','jobs','checks')}
                origin=self.processes.maintained(self.modules[1],directory/'subject.json',directory/'attestation.sigstore.json',policy,
                    run=run,jobs=frame['jobs'],checks=frame['checks'],metadata=self.api.metadata,
                    source_bytes=self.source,trusted_root=self.trust,reobserve=reobserve,parser=self.parse)
                result=self.complete(name,members['subject.json'],subject,frame,origin,owned,context)
                if name=='review':
                    decision=self.reviews.observe(self.reviews.API(self.repository,'brokered-read-only'),
                        self.runs['pull_request']['number'],self.policy['repository_id'])
                    require(decision==result['decision'],'Current complete review census differs from the signed decision')
                    self.decisions[key]=decision
                self.frames[key]=frame;self.results[key]=result
                if mode=='pull_request':
                    contexts=[row['name'] for row in frame['jobs']['jobs'] if row.get('status')=='completed'
                              and row.get('conclusion')=='success']
                    for context_name in contract(self.repository)['contexts']:
                        if context_name in contexts:
                            require(context_name not in self.bindings,'A required context has ambiguous owning signed families')
                            self.bindings[context_name]={'origin_status':origin['status'],'closure_status':origin['closure']['status'],
                                'run_id':run['id'],'attempt':run['run_attempt'],'workflow_id':run['workflow_id'],
                                'path':run['path'],'event':run['event']}
        # Each retained frame just passed the maintained verifier's complete
        # final reobservation. Reuse those physical rows only inside this
        # initial census; its final run and collection reads remain independent.
        self.check_contexts(frames={frame['run']['id']:frame for frame in self.frames.values()})
        heads={frame['run']['head_sha'] for (mode,_),frame in self.frames.items() if mode=='pull_request'}
        require(len(heads)==1,'Production roles do not attach the same current PR head')
        main_heads={frame['run']['head_sha'] for (mode,_),frame in self.frames.items() if mode=='manual'}
        require(len(main_heads)==1,'Applicable manual families must test the same current accepted main')
        summary={'schema':1,'repository':self.repository,'repository_id':self.policy['repository_id'],
            'policy_sha256':self.value['policy_sha256'],'policy_admission_request':self.value['request_sha256'],
            'pull_request':self.runs['pull_request']['number'],'head':next(iter(heads)),
            'accepted_main':next(iter(main_heads)),
            'roles':{mode+':'+name:{'run_id':frame['run']['id'],'attempt':frame['run']['run_attempt'],
                    'subject_sha256':self.results[(mode,name)]['origin']['subject_sha256']}
                     for (mode,name),frame in self.frames.items()},
            'required_contexts':contract(self.repository)['contexts'],'current_production_proof':True,
            'writer_grants':False}
        return Capability(self,summary,_TOKEN)

    def snapshot(self,run_id,repository):
        """One collection phase shares only its independently observed namespace."""
        run=self.api.request('/actions/runs/'+str(run_id))
        from scripts.governance.transition.requests import revision
        revision(run.get('head_sha'))
        require(type(run.get('run_attempt')) is int and run['run_attempt']>0
            and type(run.get('check_suite_id')) is int and run['check_suite_id']>0,
            'Complete actual production attempt identity required')
        attempt=self.api.request('/actions/runs/'+str(run_id)+'/attempts/'+str(run['run_attempt']))
        frame={'repository':repository,'run':run,'attempt':attempt}
        return self.refreshed(frame)

    def refreshed(self,frame,*,checks=None,metadata=None):
        """Refresh physical rows; retain only already authenticated immutable attempt metadata."""
        run=frame['run']
        jobs=self.api.pages('/actions/runs/'+str(run['id'])+'/attempts/'+str(run['run_attempt'])+'/jobs','jobs')
        if checks is None:
            checks=self.api.pages('/check-suites/'+str(run['check_suite_id'])+'/check-runs','check_runs')
        else:
            rows=[row for row in checks['check_runs'] if row.get('check_suite',{}).get('id')==run['check_suite_id']]
            checks={'total_count':len(rows),'check_runs':rows}
        current=self.api.request('/actions/runs/'+str(run['id']))
        require(current==run,'Production attempt changed during final physical census')
        return {**frame,'run':current,'jobs':jobs,'checks':checks,
                'repository':frame['repository'] if metadata is None else metadata}

    def check_contexts(self,*,frames=None,checks=None,catalogues=None):
        if not self.bindings:return
        head=next(frame['run']['head_sha'] for (mode,_),frame in self.frames.items() if mode=='pull_request')
        owner=self;latest={}
        class Census:
            # Reuse only the first complete observations of this ONE final
            # phase. The owning census then independently repeats collections.
            used=set()
            def snapshot(self,run):
                if frames is not None and run in frames:return frames[run]
                return owner.api.snapshot(run)
            def pages(self,path,member):
                if path not in self.used:
                    self.used.add(path)
                    if checks is not None and path=='/commits/'+head+'/check-runs':return checks[head]
                    if catalogues is not None and path in catalogues:return catalogues[path]
                value=owner.api.pages(path,member)
                if member=='workflow_runs':latest[path]=value
                return value
            def request(self,path):return owner.api.request(path)
        census.observe(Census(),head,contract(self.repository)['contexts'],self.bindings)
        # The final independently repeated catalogues cover manual executions
        # as well as PR contexts; a newly queued manual run also supersedes.
        for (mode,name),frame in self.frames.items():
            run=frame['run'];path='/actions/workflows/'+str(run['workflow_id'])+'/runs'
            rows=latest.get(path,{}).get('workflow_runs')
            require(isinstance(rows,list),'Final complete producer catalogue is unavailable')
            events=({'workflow_dispatch'} if mode=='manual' else
                {'pull_request_target','pull_request_review'} if name=='review' else {'pull_request'})
            candidates=[row for row in rows if row.get('event') in events and row.get('head_sha')==run['head_sha']]
            require(candidates,'Final production role disappeared')
            selected=max(candidates,key=lambda row:(row['run_number'],row['id']))
            require(selected['id']==run['id'] and selected.get('run_attempt')==run['run_attempt']
                    and selected.get('status')=='completed' and selected.get('conclusion')=='success',
                    'A newer or changed manual/PR production role supersedes final admission')

    def fresh(self):
        self.admitted.recheck();frames={};checks={};catalogues={}
        metadata=self.api.metadata(self.repository);main=None
        for (mode,name),frame in self.frames.items():
            if mode=='manual' and main is None:main=self.api.request('/commits/main').get('sha')
            self.current(mode,name,frame,catalogues=catalogues,observed_main=main if mode=='manual' else None)
            head=frame['run']['head_sha']
            if head not in checks:checks[head]=self.api.pages('/commits/'+head+'/check-runs','check_runs')
            after=self.refreshed(frame,checks=checks[head],metadata=metadata)
            require(after==frame,'Complete production job/check population changed')
            frames[frame['run']['id']]=after
            if name=='review':
                decision=self.reviews.observe(self.reviews.API(self.repository,'brokered-read-only'),
                    self.runs['pull_request']['number'],self.policy['repository_id'])
                require(decision==self.decisions[(mode,name)],'Current complete review decision changed or was revoked')
        self.check_contexts(frames=frames,checks=checks,catalogues=catalogues)
        self.admitted.recheck()
