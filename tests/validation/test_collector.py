"""Trusted collection rechecks original artifacts and every native executor."""
import copy
import hashlib
import importlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts.validation.github.contracts import COMMANDS, DUTIES, GOVERNANCE, SIGNER
from tests.validation.fixtures import frame, modules


STANDARD = '8f0e4a8a49d89c2a5b2130e2d9965a412cd33528'
SOURCE = {'repository':'bijux/bijux-iac','repository_id':1223469411,'owner_id':222414480}
SCOPE = ['bijux-atlas','bijux-canon','bijux-core','bijux-genomics','bijux-gnss',
         'bijux-masterclass','bijux-ontology','bijux-phylogenetics','bijux-pollenomics',
         'bijux-proteomics','bijux-ro-crate-node','bijux.github.io']


def encoded(value):
    return (json.dumps(value,sort_keys=True,separators=(',',':'))+'\n').encode()


class CollectorTests(unittest.TestCase):
    def setUp(self):
        (Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/collector-tests').mkdir(parents=True,exist_ok=True)
        _,_,family,artifacts,native=modules()
        self.modules=(family.population,artifacts.archive_members,native.NativeAPI)
        self.frame=frame(); self.frame['jobs']['jobs']=[]; self.frame['checks']['check_runs']=[]
        names=['iac / contracts','iac / terraform format','iac / terraform validation',
               'iac / pinned standards','iac / plan','iac / governance','iac / origin / execution origin']
        for index,name in enumerate(names):
            sample=frame(name); job=sample['jobs']['jobs'][0]; check=sample['checks']['check_runs'][0]
            job.update(id=100+index,check_run_url=job['check_run_url'].rsplit('/',1)[0]+'/'+str(200+index))
            check.update(id=200+index,url=job['check_run_url'])
            if name!=SIGNER:
                job.update(status='completed',conclusion='success',completed_at='2026-12-01T00:00:02Z')
                check.update(status='completed',conclusion='success')
            self.frame['jobs']['jobs'].append(job);self.frame['checks']['check_runs'].append(check)
        self.frame['jobs']['total_count']=self.frame['checks']['total_count']=7
        self.environment=dict(GITHUB_ACTIONS='true',GITHUB_REPOSITORY='bijux/bijux-iac-qualification',
            GITHUB_REPOSITORY_ID='1513781654',GITHUB_REPOSITORY_OWNER_ID='222414480',
            GITHUB_RUN_ID='9',GITHUB_RUN_ATTEMPT='1',GITHUB_SHA='a'*40,
            GITHUB_EVENT_NAME='pull_request',GITHUB_REF='refs/pull/1/merge',GITHUB_ACTOR_ID='222414480',
            GITHUB_JOB='origin',TESTED_SOURCE_REVISION='d'*40)
        self.pr=dict(number=1,state='open',head=dict(sha='b'*40,repo=dict(id=1513781654)),
                     base=dict(sha='c'*40,ref='main',repo=dict(id=1513781654)))
        self.event=dict(repository=self.frame['repository'],sender=dict(id=222414480),
                        number=1,pull_request=copy.deepcopy(self.pr))
        self.identity=dict(schema=1,authority='validation-only',scope='isolated-qualification-only',
            execution_repository='bijux/bijux-iac-qualification',execution_repository_id=1513781654,
            owner_id=222414480,run_id=9,attempt=1,workflow_id=7,check_suite_id=5,event='pull_request',
            root_path='.github/workflows/github-governance-plan.yml',standard=STANDARD,
            source=dict(context_source_revision='a'*40,native_head_sha='b'*40,pull_request=1,
                head='b'*40,base='c'*40,relationship='independently-read-test-merge'),
            tested_source={**SOURCE,'revision':'d'*40},application_ready=False,remote_writes=False)
        self.config=dict(schema=1,standard=STANDARD,events=['pull_request','workflow_dispatch'],source=SOURCE,
            owners={name:dict(frontend=False,timeout_seconds=1200) for name in names[:-1]},
            signer=SIGNER,plan_scope=SCOPE,terraform=dict(schema_version=1,version='1.16.5',
                platform='linux_amd64',archive_sha256='1'*64,executable_sha256='2'*64,release_sha256='3'*64),
            runtime_contract=dict(base_image='mcr.microsoft.com/playwright@sha256:'+'4'*64,supply_lock_sha256='5'*64),
            required_contexts=['policy / github','policy / pr approval','std / standard','std / report',
                               'iac / contracts','iac / plan','iac / governance'])
        self.inputs={'inventory/repositories.json':'6'*64,'.github/standards/bijux-std.sha':'7'*64}
        self.plan=dict(github_authentication='anonymous',scope=SCOPE,public_reads={'failures':0},
            application_ready=False,remote_writes=False,plan=dict(status='planned',privileged=False,
                remote_writes=False,commit='d'*40,input_digests=self.inputs,
                authority_roles=dict(github_development=SCOPE,gitlab_development=['bijux-iac','bijux-std'])))
        self.records={};self.inventory=[];self.bodies={};self.metadata={}
        for duty,owner in DUTIES.items():
            value=dict(schema=1,duty=duty,status='passed',native=self.native(owner),input_digests=self.inputs,
                commands=[dict(argv=argv,returncode=0,stdout_sha256='8'*64,stderr_sha256='9'*64)
                          for argv in COMMANDS[duty]],application_ready=False,remote_writes=False)
            if duty in {'terraform-format','terraform-validate','plan'}:value['terraform']=self.config['terraform']
            if duty=='plan':value['plan']=self.plan
            self.records[duty]=value;self.put(duty,value)
        sidecars=[]
        for duty,owner in DUTIES.items():
            item=next(x for x in self.inventory if x['name']=='iac-duty-'+duty+'-9-1')
            job=next(x for x in self.frame['jobs']['jobs'] if x['name']==owner)
            sidecars.append(dict(duty=duty,owner=owner,job_id=job['id'],check_run_url=job['check_run_url'],
                artifact_id=item['id'],archive_sha256=item['digest'][7:],member=duty+'.json',
                member_sha256=hashlib.sha256(encoded(self.records[duty])).hexdigest()))
        reporting=copy.deepcopy(self.frame);reporting['jobs']['jobs']=[x for x in reporting['jobs']['jobs'] if x['name']!=SIGNER]
        reporting['jobs']['total_count']=6
        for row in reporting['jobs']['jobs']:
            if row['name']==GOVERNANCE:row.update(status='in_progress',conclusion=None,completed_at=None)
        for row in reporting['checks']['check_runs']:
            if row['name']==GOVERNANCE:row.update(status='in_progress',conclusion=None)
        self.governance=dict(schema=1,validation='passed',report_completion='pending',origin_verification='unavailable',
            native=self.native(GOVERNANCE),native_owners=family.population(self.config['owners'],reporting,active_report=GOVERNANCE),
            artifacts=sidecars,input_digests=self.inputs,plan_summary=self.plan)
        self.put('governance',self.governance)
        fixture=self
        class API(native.NativeAPI):
            def __init__(self):
                super().__init__('bijux/bijux-iac-qualification','read-only-fixture')
                self.frames=[copy.deepcopy(fixture.frame),copy.deepcopy(fixture.frame)];self.index=0;self.current=None
            def snapshot(self,run):
                self.current=self.frames[min(self.index,len(self.frames)-1)];self.index+=1
                return super().snapshot(run)
            def request(self,path,**keywords):
                self.reserve()
                rows={'':self.current['repository'],'/actions/runs/9':self.current['run'],
                    '/actions/runs/9/attempts/1':self.current['attempt'],'/pulls/1':fixture.pr,
                    '/git/commits/'+'a'*40:dict(sha='a'*40,parents=[dict(sha='c'*40),dict(sha='b'*40)])}
                if path in rows:return copy.deepcopy(rows[path])
                if path.startswith('/actions/runs/9/attempts/1/jobs?'):return copy.deepcopy(self.current['jobs'])
                if path.startswith('/check-suites/5/check-runs?'):return copy.deepcopy(self.current['checks'])
                if path.startswith('/actions/runs/9/artifacts?'):return dict(total_count=len(fixture.inventory),artifacts=copy.deepcopy(fixture.inventory))
                if path.startswith('/actions/artifacts/'):
                    parts=path.split('/');ident=int(parts[3])
                    return fixture.bodies[ident] if path.endswith('/zip') else copy.deepcopy(fixture.metadata[ident])
                raise ValueError('Unexpected fixture API route')
        self.api=API()

    def native(self,owner):
        job=next(x for x in self.frame['jobs']['jobs'] if x['name']==owner)
        return {**self.identity,'job_name':owner,'job_id':job['id'],'check_run_url':job['check_run_url']}

    def put(self,duty,value):
        name=('iac-governance-' if duty=='governance' else 'iac-duty-'+duty+'-')+'9-1'
        row=next((x for x in self.inventory if x['name']==name),None)
        ident=row['id'] if row else 300+len(self.inventory)
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as archive:archive.writestr(duty+'.json',encoded(value))
        body=stream.getvalue();metadata=dict(id=ident,name=name,expired=False,digest='sha256:'+hashlib.sha256(body).hexdigest(),
            workflow_run=dict(id=9,repository_id=1513781654,head_sha='b'*40))
        if row:row.update(metadata)
        else:self.inventory.append(metadata)
        self.metadata[ident]=metadata;self.bodies[ident]=body

    def collector(self):
        try:return importlib.import_module('scripts.validation.github.collector')
        except ModuleNotFoundError:self.fail('Trusted infrastructure collector is not implemented')

    def collect(self):
        with patch('scripts.validation.github.evidence.source_inputs.observe',return_value=copy.deepcopy(self.inputs)):
            return self.collector().collect(self.api,self.environment,self.config,event=self.event,modules=self.modules)

    def test_complete_original_duties_and_completed_governance_admit_only_pending_signer(self):
        value=self.collect()
        self.assertEqual(value['role'],'infrastructure');self.assertEqual(value['report_completion'],'verified-success')
        self.assertEqual(value['signer_completion'],'pending');self.assertFalse(value['application_ready']);self.assertFalse(value['remote_writes'])
        self.assertEqual(value['tested_source']['revision'],'d'*40);self.assertEqual(value['context_source_revision'],'a'*40)
        self.assertEqual(value['native_head_sha'],'b'*40);self.assertEqual(value['signer']['job_id'],106)
        self.assertEqual(len(value['native_owners']),6);self.assertEqual(len(value['artifacts']),5)
        self.assertEqual(value['input_digests'],self.inputs)

    def test_missing_original_artifact_refuses(self):
        self.inventory.pop(0)
        with self.assertRaises(ValueError):self.collect()

    def test_duplicate_original_artifact_name_refuses(self):
        duplicate=copy.deepcopy(self.inventory[0]);duplicate['id']=999;self.inventory.append(duplicate)
        with self.assertRaises(ValueError):self.collect()

    def test_original_receipt_cannot_borrow_another_physical_job(self):
        self.records['contracts']['native']['job_id']=101;self.put('contracts',self.records['contracts'])
        with self.assertRaises(ValueError):self.collect()

    def test_stale_original_attempt_refuses(self):
        self.records['contracts']['native']['attempt']=2;self.put('contracts',self.records['contracts'])
        with self.assertRaises(ValueError):self.collect()

    def test_changed_original_body_cannot_reuse_governance_sidecar(self):
        self.records['contracts']['commands'][0]['stdout_sha256']='0'*64;self.put('contracts',self.records['contracts'])
        with self.assertRaises(ValueError):self.collect()

    def test_governance_cannot_borrow_a_duty_executor(self):
        self.governance['native']['job_id']=100;self.put('governance',self.governance)
        with self.assertRaises(ValueError):self.collect()

    def test_governance_cannot_drop_an_owner(self):
        self.governance['native_owners'].pop();self.put('governance',self.governance)
        with self.assertRaises(ValueError):self.collect()

    def test_governance_cannot_claim_an_earlier_tested_source(self):
        self.governance['native']=copy.deepcopy(self.governance['native'])
        self.governance['native']['tested_source']={**SOURCE,'revision':'e'*40};self.put('governance',self.governance)
        with self.assertRaises(ValueError):self.collect()

    def test_failed_or_cancelled_prerequisite_refuses(self):
        for conclusion in ['failure','cancelled']:
            self.api.index=0
            for native in self.api.frames:
                native['jobs']['jobs'][0]['conclusion']=conclusion;native['checks']['check_runs'][0]['conclusion']=conclusion
            with self.subTest(conclusion=conclusion),self.assertRaises(ValueError):self.collect()

    def test_completed_signer_does_not_masquerade_as_current_execution(self):
        for native in self.api.frames:
            native['jobs']['jobs'][-1].update(status='completed',conclusion='success',completed_at='2026-12-01T00:00:02Z')
            native['checks']['check_runs'][-1].update(status='completed',conclusion='success')
        with self.assertRaises(ValueError):self.collect()

    def test_latest_frame_change_refuses_before_any_subject_is_returned(self):
        self.api.frames[1]['run']['run_attempt']=2
        with self.assertRaises(ValueError):self.collect()

    def test_wrong_signer_contract_refuses(self):
        self.config['signer']='another / origin'
        with self.assertRaises(ValueError):self.collect()

    def test_unexpected_native_owner_and_wrong_app_refuse(self):
        for change in ['owner','app']:
            self.api.index=0;self.api.frames=[copy.deepcopy(self.frame),copy.deepcopy(self.frame)]
            for native in self.api.frames:
                if change=='owner':native['jobs']['jobs'][0]['name']='unowned / job'
                else:native['checks']['check_runs'][0]['app']['id']=1
            with self.subTest(change=change),self.assertRaises(ValueError):self.collect()

    def test_corrupt_artifact_body_cannot_use_authenticated_metadata(self):
        self.bodies[self.inventory[0]['id']]=b'corrupt archive'
        with self.assertRaises(ValueError):self.collect()

    def test_five_matching_but_wrong_input_maps_cannot_replace_independent_source(self):
        wrong={name:'0'*64 for name in self.inputs}
        for duty in DUTIES:
            self.records[duty]['input_digests']=wrong
            if duty=='plan':self.records[duty]['plan']['plan']['input_digests']=wrong
            self.put(duty,self.records[duty])
        self.governance['input_digests']=wrong
        for sidecar in self.governance['artifacts']:
            duty=sidecar['duty'];metadata=next(row for row in self.inventory if row['id']==sidecar['artifact_id'])
            sidecar['archive_sha256']=metadata['digest'][7:]
            sidecar['member_sha256']=hashlib.sha256(encoded(self.records[duty])).hexdigest()
        self.put('governance',self.governance)
        with self.assertRaises(ValueError):self.collect()

    def bundle(self,root):
        source=root/'source';output=root/'origin';output.mkdir()
        (source/'scripts/validation/github').mkdir(parents=True)
        (source/'scripts/validation/github/collector.py').write_text('raise RuntimeError("must never execute data")\n')
        (source/'accepted-contract.json').write_bytes(encoded(self.config))
        values={p.relative_to(source).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in source.rglob('*') if p.is_file()}
        (output/'source-inputs.json').write_bytes(encoded(values))
        return source,output,values

    def test_main_retains_bound_source_hashes_without_mutating_native_context_or_executing_data(self):
        folder=Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/collector-tests'
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            source,output,values=self.bundle(Path(directory));event=Path(directory)/'event.json';event.write_bytes(encoded(self.event))
            environment={**self.environment,'GITHUB_EVENT_PATH':str(event)};previous=copy.deepcopy(environment)
            with patch('scripts.validation.github.evidence.source_inputs.observe',return_value=copy.deepcopy(self.inputs)):
                self.collector().main(environment,root=source,output=output,api=self.api,modules=self.modules)
            value=json.loads((output/'subject.json').read_bytes())
            self.assertEqual(environment,previous);self.assertEqual(value['source_inputs'],values)
            self.assertEqual(value['source_inputs_sha256'],hashlib.sha256((output/'source-inputs.json').read_bytes()).hexdigest())
            self.assertEqual(value['tested_source']['revision'],'d'*40)
            with self.assertRaises(FileExistsError):self.collector().main(environment,root=source,output=output,api=self.api,modules=self.modules)

    def test_source_inventory_refuses_missing_changed_and_untracked_members(self):
        folder=Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/collector-tests'
        for change in ['missing','changed','extra','linked-directory']:
            with self.subTest(change=change),tempfile.TemporaryDirectory(dir=folder) as directory:
                source,output,_=self.bundle(Path(directory));member=source/'scripts/validation/github/collector.py'
                if change=='missing':member.unlink()
                elif change=='changed':member.write_text('changed')
                elif change=='extra':(source/'unreviewed.py').write_text('unreviewed')
                else:(source/'unreviewed').symlink_to(output,target_is_directory=True)
                with self.assertRaises(ValueError):self.collector().source_inputs(source,output/'source-inputs.json')
