"""Complete check populations cannot hide unsuccessful or superseding producers."""
import copy
import unittest
from scripts.validation.github import census
from tests.validation.fixtures import frame,modules


class CensusTests(unittest.TestCase):
    def setUp(self):
        self.native=frame();self.run=self.native['run'];self.run.update(status='completed',conclusion='success',run_number=1)
        self.native['jobs']['jobs'][0].update(status='completed',conclusion='success')
        self.native['checks']['check_runs'][0].update(status='completed',conclusion='success')
        self.checks=copy.deepcopy(self.native['checks']);self.runs=[copy.deepcopy(self.run)]
        self.declared={'iac / contracts':{'origin_status':'verified','closure_status':'verified','run_id':9,'attempt':1,
            'workflow_id':7,'path':self.run['path'],'event':'pull_request'}}
        owner=self
        class API:
            def pages(self,path,collection):
                return copy.deepcopy(owner.checks if collection=='check_runs' else {'total_count':len(owner.runs),'workflow_runs':owner.runs})
            def snapshot(self,run):return copy.deepcopy(owner.native)
            def request(self,path):return copy.deepcopy(owner.run)
        self.api=API()

    def observe(self):return census.observe(self.api,'b'*40,['iac / contracts'],self.declared)

    def test_complete_independent_current_context_qualifies(self):self.assertEqual(self.observe()['status'],'verified')

    def test_newer_failed_check_cannot_borrow_old_success(self):
        self.checks['check_runs'].append({**self.checks['check_runs'][0],'id':99,'conclusion':'failure'})
        self.checks['total_count']=2
        with self.assertRaises(ValueError):self.observe()

    def test_newer_failed_run_cannot_borrow_old_check(self):
        self.runs.append({**self.run,'id':10,'run_number':2,'conclusion':'failure'})
        with self.assertRaises(ValueError):self.observe()

    def test_new_producer_without_a_scheduled_check_refuses_final_readback(self):
        original=self.api.pages;reads=0
        def pages(path,collection):
            nonlocal reads
            if collection=='workflow_runs':
                reads+=1
                if reads>1:self.runs.append({**self.run,'id':10,'run_number':2,'status':'queued','conclusion':None})
            return original(path,collection)
        self.api.pages=pages
        with self.assertRaises(ValueError):self.observe()

    def test_newer_attempt_or_borrowed_suite_refuses(self):
        self.run['run_attempt']=2
        with self.assertRaises(ValueError):self.observe()
        self.run['run_attempt']=1;self.checks['check_runs'][0]['check_suite']['id']=99
        with self.assertRaises(ValueError):self.observe()

    def test_missing_context_or_unverified_producer_refuses(self):
        self.checks={'total_count':0,'check_runs':[]}
        with self.assertRaises(ValueError):self.observe()

        self.declared['iac / contracts']['origin_status']='unavailable'
        with self.assertRaises(ValueError):self.observe()

    def paged(self,mode=None):
        owner=self;rows=[{**self.checks['check_runs'][0],'id':1000+index,'name':'unrelated '+str(index)} for index in range(100)]
        rows+=self.checks['check_runs'];native=modules()[-1]
        class API(native.NativeAPI):
            def __init__(self):super().__init__('bijux/bijux-iac-qualification','fixture-read-only');self.observed=[]
            def snapshot(self,run):return copy.deepcopy(owner.native)
            def request(self,path,**kwargs):
                self.reserve();self.observed.append(path)
                if path.startswith('/commits/'):
                    assert path.endswith('&filter=all')
                    second='page=2&' in path
                    page=rows[100:] if second else rows[:100]
                    if second and mode=='omitted':page=[]
                    if second and mode=='duplicate':page=[rows[0]]
                    return {'total_count':101,'check_runs':copy.deepcopy(page)}
                if path.startswith('/actions/workflows/'):
                    return {'total_count':1,'workflow_runs':[copy.deepcopy(owner.run)]}
                return copy.deepcopy(owner.run)
        return API()

    def test_required_context_on_second_filter_all_page_qualifies(self):
        self.api=self.paged();value=self.observe();self.assertEqual(value['total_checks'],101)
        self.assertEqual(sum('filter=all' in path for path in self.api.observed),4)

    def test_missing_or_duplicate_filter_all_page_refuses(self):
        for mode in ['omitted','duplicate']:
            self.api=self.paged(mode)
            with self.subTest(mode=mode),self.assertRaises(ValueError):self.observe()
