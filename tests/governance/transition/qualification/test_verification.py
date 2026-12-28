"""Current production relationships remain independent of signed candidate claims."""
import copy
import unittest
from scripts.governance.transition.qualification import verification as v
from scripts.governance.transition.github.native_policy import contract


class CurrentProductionTests(unittest.TestCase):
    def setUp(self):
        self.proofs=object.__new__(v.Proofs);self.proofs.repository='bijux/bijux-iac'
        self.proofs.policy={'repository_id':1223469411,'roles':{'review':{'workflow_id':8,'root_path':'.github/workflows/review-decision.yml'},
            'common':{'workflow_id':9,'root_path':'.github/workflows/infrastructure-common.yml'}}}
        self.proofs.runs={'pull_request':{'number':7}};self.head='a'*40;self.base='b'*40;self.merge='c'*40
        self.run={'id':10,'run_number':2,'run_attempt':1,'event':'pull_request_review','head_sha':self.head,
            'status':'completed','conclusion':'success','workflow_id':8,'path':'.github/workflows/review-decision.yml',
            'repository':{'id':1223469411}}
        self.pull={'state':'open','draft':False,'head':{'sha':self.head,'repo':{'id':1223469411}},
            'base':{'sha':self.base,'repo':{'id':1223469411}},'merge_commit_sha':self.merge}
        self.rows=[copy.deepcopy(self.run)];self.parents=[self.base,self.head]
        owner=self
        class API:
            def pages(self,path,member):return {'workflow_runs':copy.deepcopy(owner.rows)}
            def request(self,path):
                if path.startswith('/pulls/'):return copy.deepcopy(owner.pull)
                if path.startswith('/git/commits/'):return {'sha':path.rsplit('/',1)[1],'parents':[{'sha':sha} for sha in owner.parents]}
                return {'sha':owner.base}
        self.proofs.api=API()

    def test_actual_test_merge_is_distinct_from_pr_attachment_and_target_base(self):
        self.assertEqual(self.proofs.current('pull_request','review',{'run':self.run}),
                         (self.merge,'refs/pull/7/merge'))
        self.run['event']='pull_request_target';self.rows=[copy.deepcopy(self.run)]
        self.assertEqual(self.proofs.current('pull_request','review',{'run':self.run}),
                         (self.base,'refs/heads/main'))

    def test_new_failed_opposite_review_event_supersedes_signed_success(self):
        self.rows.append({**self.run,'id':11,'run_number':3,'event':'pull_request_target','conclusion':'failure'})
        with self.assertRaisesRegex(ValueError,'newer'):self.proofs.current('pull_request','review',{'run':self.run})

    def test_foreign_namespace_stale_head_wrong_merge_and_draft_refuse(self):
        for mutate in [lambda:self.pull.update(draft=True),
                       lambda:self.pull['head'].update(sha='d'*40),
                       lambda:self.pull['head']['repo'].update(id=1513781654),
                       lambda:self.parents.reverse()]:
            self.setUp();mutate()
            with self.assertRaises(ValueError):self.proofs.current('pull_request','review',{'run':self.run})

    def test_manual_requires_actual_current_main_and_registered_production_workflow(self):
        self.run.update(workflow_id=9,path='.github/workflows/infrastructure-common.yml',event='workflow_dispatch',
                        head_branch='main',head_sha=self.base);self.rows=[copy.deepcopy(self.run)]
        self.assertEqual(self.proofs.current('manual','common',{'run':self.run}),(self.base,'refs/heads/main'))
        self.run['head_branch']='owned-candidate'
        with self.assertRaises(ValueError):self.proofs.current('manual','common',{'run':self.run})

    def test_saved_flags_cannot_construct_a_production_capability_or_private_admission(self):
        with self.assertRaises(ValueError):v.Capability(None,{'current_production_proof':True},None)
        with self.assertRaises(ValueError):v.Proofs({'policy':'candidate'},broker=None,trusted_root='missing',runs={})

    def test_same_context_has_no_ambiguous_second_signed_producer(self):
        contexts=contract('bijux/bijux-iac')['contexts']
        self.assertEqual(len(contexts),10);self.assertEqual(len(set(contexts)),10)


class FinalPhysicalCensusTests(unittest.TestCase):
    """Exercise the actual bounded transport/current census; signatures are prior input."""
    def setUp(self):
        import importlib,json,subprocess
        from scripts.governance.transition.github.proof_transport import Reader
        from scripts.governance.transition.providers import InvocationBudget
        from tests.validation.fixtures import frame,modules
        self.clock=0.;self.calls=[];self.frames={};self.head='a'*40;self.main='b'*40
        self.metadata={'id':1223469411,'full_name':'bijux/bijux-iac','owner':{'id':222414480,'login':'bijux'},
                       'default_branch':'main','private':False}
        self.proofs=object.__new__(v.Proofs);self.proofs.repository='bijux/bijux-iac'
        self.proofs.policy={'repository_id':1223469411,'roles':{}}
        self.proofs.runs={'pull_request':{'number':7}};self.proofs.frames={};self.proofs.decisions={};self.proofs.bindings={}
        self.proofs.admitted=type('Admission',(),{'recheck':lambda owner:None})()
        for index,(mode,name,names) in enumerate([
                ('pull_request','common',['policy / github','std / standard','std / report','common / origin / execution origin']),
                ('pull_request','review',['policy / pr approval','review / origin / execution origin']),
                ('pull_request','infrastructure',['iac / contracts','iac / terraform format','iac / terraform validation','iac / pinned standards',
                                                 'iac / plan','iac / governance','iac / origin / execution origin']),
                ('manual','common',['policy / github','std / standard','std / report','common / origin / execution origin']),
                ('manual','infrastructure',['iac / contracts','iac / terraform format','iac / terraform validation','iac / pinned standards',
                                         'iac / plan','iac / governance','iac / origin / execution origin'])]):
            number=index+1;workflow={'common':11,'review':12,'infrastructure':13}[name]
            path=contract('bijux/bijux-iac')['declaration']['producer_bindings']['roles'][name]['root']
            self.proofs.policy['roles'][name]={'root_path':path,'workflow_id':workflow}
            value=frame();value['repository']=copy.deepcopy(self.metadata)
            value['run'].update(id=number,repository=copy.deepcopy(self.metadata),head_sha=self.head if mode=='pull_request' else self.main,
                event='workflow_dispatch' if mode=='manual' else 'pull_request_review' if name=='review' else 'pull_request',
                head_branch='main' if mode=='manual' else 'topic',path=path,workflow_id=workflow,check_suite_id=number+10,
                run_number=number,status='completed',conclusion='success')
            value['attempt']={**value['run'],'run_started_at':'2026-12-01T00:00:00Z'}
            jobs=[];checks=[]
            for i,context in enumerate(names):
                sample=frame(context);job=sample['jobs']['jobs'][0];check=sample['checks']['check_runs'][0]
                identity=number*100+i+1;url='https://api.github.com/repos/bijux/bijux-iac/check-runs/'+str(identity)
                conclusion='skipped' if mode=='manual' and context=='policy / github' else 'success'
                job.update(id=identity,run_id=number,head_sha=value['run']['head_sha'],check_run_url=url,
                           status='completed',conclusion=conclusion,completed_at='2026-12-01T00:00:03Z')
                check.update(id=identity,url=url,head_sha=value['run']['head_sha'],check_suite={'id':number+10},
                             status='completed',conclusion=conclusion)
                jobs.append(job);checks.append(check)
                if mode=='pull_request' and context in contract('bijux/bijux-iac')['contexts']:
                    run=value['run'];self.proofs.bindings[context]={'origin_status':'verified','closure_status':'verified',
                        'run_id':number,'attempt':1,'workflow_id':workflow,'path':path,'event':run['event']}
            value['jobs']={'total_count':len(jobs),'jobs':jobs};value['checks']={'total_count':len(checks),'check_runs':checks}
            self.frames[number]=value;self.proofs.frames[(mode,name)]=copy.deepcopy(value)
        self.proofs.decisions[('pull_request','review')]={'represented-current-decision':True}
        self.proofs.reviews=type('Reviews',(),{'API':lambda *args:None,
            'observe':lambda *args:{'represented-current-decision':True}})()
        _,attestation,_,_,native=modules();closure=importlib.import_module(attestation.__package__+'.closure')
        owner=self
        def execute(argv,**kwargs):
            self.calls.append(argv);self.clock+=1.25
            path=next(arg for arg in argv if arg.startswith('repos/')).removeprefix('repos/bijux/bijux-iac')
            path=path.split('?')[0];row=None
            if path=='':row=self.metadata
            elif path.startswith('/actions/runs/'):
                number=int(path.split('/')[3]);value=self.frames[number]
                row=value['jobs'] if path.endswith('/jobs') else value['attempt'] if '/attempts/' in path else value['run']
            elif path.startswith('/actions/workflows/'):
                workflow=int(path.split('/')[3]);rows=[value['run'] for value in self.frames.values() if value['run']['workflow_id']==workflow]
                row={'total_count':len(rows),'workflow_runs':rows}
            elif path.startswith('/commits/') and path.endswith('/check-runs'):
                head=path.split('/')[2];rows=[row for value in self.frames.values() if value['run']['head_sha']==head for row in value['checks']['check_runs']]
                row={'total_count':len(rows),'check_runs':rows}
            elif path.startswith('/pulls/'):
                row={'state':'open','draft':False,'head':{'sha':self.head,'repo':{'id':1223469411}},
                    'base':{'sha':self.main,'repo':{'id':1223469411}},'merge_commit_sha':'c'*40}
            elif path.startswith('/git/commits/'):
                row={'sha':path.rsplit('/',1)[1],'parents':[{'sha':self.main},{'sha':self.head}]}
            elif path=='/commits/main':row={'sha':self.main}
            else:raise AssertionError(path)
            return subprocess.CompletedProcess(argv,0,json.dumps(row).encode(),b'')
        self.budget=InvocationBudget(execute=execute,clock=lambda:self.clock)
        class Broker:
            write_enabled=False;environment={};pins={'github':{'path':'/represented/gh'}}
            execute=owner.budget
            def check_origin(self,provider):pass
            def check_binary(self,provider):pass
            def check_environment(self):pass
        self.proofs.api=Reader('bijux/bijux-iac',broker=Broker(),native_class=native.NativeAPI,closure=closure)

    def test_all_five_final_physical_families_use_one_complete_check_census_per_distinct_head(self):
        self.proofs.fresh()
        self.assertLess(self.budget.calls,45)
        self.assertLess(self.clock,60)
        paths=[next(arg for arg in argv if arg.startswith('repos/')) for argv in self.calls]
        manual='/commits/'+self.main+'/check-runs'
        self.assertEqual(sum(manual in path for path in paths),1)
        self.assertTrue(all(any('/actions/runs/'+str(number)+'/attempts/1/jobs' in path for path in paths)
                            for number in self.frames))

    def test_manual_job_or_physical_check_disappearance_refuses(self):
        for field in ('jobs','checks'):
            self.setUp();key='jobs' if field=='jobs' else 'check_runs'
            self.frames[4][field][key].pop();self.frames[4][field]['total_count']-=1
            with self.subTest(field=field),self.assertRaises(ValueError):self.proofs.fresh()

    def test_new_manual_execution_in_final_repeated_catalogue_supersedes_proof(self):
        original=self.proofs.api.pages;counts={}
        def pages(path,member):
            result=original(path,member);counts[path]=counts.get(path,0)+1
            if path=='/actions/workflows/11/runs':
                result['workflow_runs'].append({**self.frames[4]['run'],'id':40,'run_number':99,
                                               'status':'queued','conclusion':None})
                result['total_count']+=1
            return result
        self.proofs.api.pages=pages
        with self.assertRaisesRegex(ValueError,'newer or changed manual'):
            self.proofs.check_contexts(frames={number:value for number,value in self.frames.items()})

    def test_final_shared_budget_exhaustion_is_unavailable_without_a_writer(self):
        self.budget.maximum_calls=10
        with self.assertRaises(ValueError):self.proofs.fresh()
        self.assertFalse(self.proofs.api.broker.write_enabled)


class ReviewResponseBudgetTests(unittest.TestCase):
    def test_rest_uses_actual_response_bytes_and_checks_cumulative_bound_after_read(self):
        from tests.validation.fixtures import modules
        class API:
            repository='bijux/bijux-iac';bytes=0
            def request(self,path,**kwargs):
                self.bytes+=1024*1024;return {'small':'decoded value'}
        observed=v.review_module(API(),modules()[0]).API('bijux/bijux-iac','brokered')
        for _ in range(16):observed.rest('/pulls/7')
        with self.assertRaisesRegex(ValueError,'byte/time'):observed.rest('/pulls/7')

    def test_rest_response_latency_cannot_outlive_the_maintained_review_deadline(self):
        from unittest.mock import patch
        from tests.validation.fixtures import modules
        clock=[0.]
        class API:
            repository='bijux/bijux-iac';bytes=0
            def request(self,path,**kwargs):
                self.bytes+=2;clock[0]=61.;return {}
        module=v.review_module(API(),modules()[0])
        with patch.object(v.time,'monotonic',side_effect=lambda:clock[0]):
            observed=module.API('bijux/bijux-iac','brokered')
            with self.assertRaisesRegex(ValueError,'byte/time'):observed.rest('/pulls/7')
