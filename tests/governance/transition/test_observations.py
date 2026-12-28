"""Exercise provider pagination, terminal evidence and independent census refusal."""
import copy
import unittest
from scripts.governance.transition.observations import Census


class Broker:
    def __init__(self,results):self.results=list(results);self.paths=[]
    def read_response(self,provider,path):
        self.paths.append((provider,path));return copy.deepcopy(self.results.pop(0))


def github(rows,links=None,total=None):
    return {'status':200,'pagination':{} if links is None else {'link':links},
            'body':rows if total is None else {'workflows':rows,'total_count':total}}


def link(page,relation='next'):
    return {'relation':relation,'page':page,'per_page':100}


def gitlab(rows,*,total,page=1,pages=1,next_page=None):
    return {'status':200,'pagination':{'x-total':total,'x-total-pages':pages,'x-page':page,
            'x-per-page':100,'x-next-page':next_page,'x-prev-page':page-1 if page>1 else None},'body':rows}


class ProviderCensusTests(unittest.TestCase):
    def test_two_page_github_census_preserves_filters_and_terminal_total(self):
        broker=Broker([github([{'id':i} for i in range(1,101)],[link(2)],101),
                       github([{'id':101}],total=101)])
        census=Census(broker)
        rows=census.pages('github','repos/bijux/bijux-iac/actions/workflows?state=all',member='workflows')
        self.assertEqual(len(rows),101)
        self.assertTrue(all('state=all&per_page=100&page=' in path for _,path in broker.paths))
        self.assertEqual(census.receipt()['read_invocations'],2)

    def test_gitlab_empty_is_demonstrated_by_full_terminal_metadata(self):
        census=Census(Broker([gitlab([],total=0)]))
        self.assertEqual(census.pages('gitlab','projects/88949971/pipelines'),[])

    def test_github_global_total_cannot_be_satisfied_by_subset(self):
        census=Census(Broker([github([{'id':1},{'id':2}],total=13)]))
        with self.assertRaises(ValueError):
            census.pages('github','repos/bijux/bijux-iac/actions/workflows',member='workflows')

    def test_missing_gitlab_total_is_not_empty(self):
        result=gitlab([],total=0);del result['pagination']['x-total']
        with self.assertRaises(ValueError):
            Census(Broker([result])).pages('gitlab','projects/88949971/pipelines')

    def test_gitlab_navigation_only_empty_and_two_page_census(self):
        def navigation(rows,page,next_page):
            value=gitlab(rows,total=0,page=page,next_page=next_page)
            del value['pagination']['x-total'];del value['pagination']['x-total-pages']
            return value
        self.assertEqual(Census(Broker([navigation([],1,None)])).pages(
            'gitlab','projects/88949971/pipelines'),[])
        first=[{'id':i} for i in range(1,101)]
        rows=Census(Broker([navigation(first,1,2),navigation([{'id':101}],2,None)])).pages(
            'gitlab','projects/88949971/pipelines')
        self.assertEqual(len(rows),101)
        for value in (navigation(first,1,None),navigation(first,1,3),navigation([],1,1)):
            with self.subTest(value=len(value['body'])),self.assertRaises(ValueError):
                Census(Broker([value])).pages('gitlab','projects/88949971/pipelines')

    def test_page_jump_loop_short_nonterminal_and_duplicate_refuse(self):
        rows=[{'id':i} for i in range(1,101)]
        cases=[[github(rows,[link(3)])],[github(rows,[link(1)])],
               [github([{'id':1}],[link(2)])],
               [github(rows,[link(2)]),github([{'id':1}])]]
        for results in cases:
            with self.subTest(results=len(results)),self.assertRaises(ValueError):
                Census(Broker(results)).pages('github','repos/bijux/bijux-iac/rulesets')

    def test_changing_total_and_false_terminal_refuse(self):
        rows=[{'id':i} for i in range(1,101)]
        for results in ([github(rows,[link(2)],101),github([{'id':101}],total=102)],
                        [github(rows,[link(2,'last')])],
                        [gitlab(rows,total=101,pages=2,next_page=None)]):
            with self.subTest(results=len(results)),self.assertRaises(ValueError):
                Census(Broker(results)).pages('github' if 'link' in results[0]['pagination']
                    else 'gitlab','repos/bijux/bijux-iac/actions/workflows',
                    member='workflows' if isinstance(results[0]['body'],dict) else None)

    def test_page_bound_and_read_byte_time_budgets_refuse(self):
        pages=[github([{'id':100*page+i} for i in range(1,101)],[link(page+2)])
               for page in range(10)]
        with self.assertRaises(ValueError):Census(Broker(pages)).pages('github','repos/bijux/bijux-iac/rulesets')
        for options in ({'maximum_reads':1},{'maximum_bytes':1}):
            census=Census(Broker([github([]),github([])]),**options)
            with self.assertRaises(ValueError):census.stable(lambda c:c.pages('github','repos/bijux/bijux-iac/rulesets'))
        times=iter([0,0,181]);census=Census(Broker([github([])]),clock=lambda:next(times))
        with self.assertRaises(ValueError):census.read('github','repos/bijux/bijux-iac')

    def test_changed_repeated_population_and_unavailable_status_refuse(self):
        census=Census(Broker([github([{'id':1}]),github([{'id':2}])]))
        with self.assertRaises(ValueError):census.stable(lambda c:c.pages('github','repos/bijux/bijux-iac/rulesets'))
        result=github([]);result['status']=403
        with self.assertRaises(ValueError):Census(Broker([result])).pages('github','repos/bijux/bijux-iac/rulesets')

    def test_current_empty_census_matches_independent_second_read(self):
        census=Census(Broker([github([]),github([])]))
        self.assertEqual(census.stable(lambda c:c.pages('github','repos/bijux/bijux-iac/rulesets')),[])

    def test_numeric_identity_order_matches_owned_resource_catalogues(self):
        rows=Census(Broker([github([{'id':100},{'id':2},{'id':30}])])).pages(
            'github','repos/bijux/bijux-iac/rulesets')
        self.assertEqual([row['id'] for row in rows],[2,30,100])
