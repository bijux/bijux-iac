"""Account for real runtime boundaries and refuse missing source/identity census."""
import copy
import json
import unittest
from unittest.mock import patch
from scripts.governance.transition import preflight
from scripts.governance.transition.observations import Census
from scripts.governance.transition.providers import TransportError
from tests.governance.transition.test_runtime import project, environments


class Fixture:
    def __init__(self):
        self.changed=False;self.failure=None;self.paths=[]
        self.pins={provider:{'path':'/fixture/'+provider,'sha256':'a'*64,'version':'1.2.3'}
                   for provider in ('github','gitlab')}
    def read_response(self,provider,path):
        self.paths.append((provider,path))
        base=path.split('?')[0]
        if self.failure==base:raise TransportError(provider,status=403)
        if base=='user':body={'id':222414480,'login':'bijux'} if provider=='github' else {'id':29627979,'username':'bijux'}
        elif base.endswith('/git/ref/heads/main'):body={'object':{'sha':'a'*40}}
        elif base.endswith('/repository/branches/main'):body={'commit':{'id':'a'*40}}
        elif base.startswith('projects/'):
            identifier=int(base.split('/')[1]);suffix='/'.join(base.split('/')[2:])
            if not suffix:body=project(identifier,identifier in (88949531,88950131))
            elif suffix=='protected_environments':body=environments(identifier)
            else:body=[]
        elif base in {'repos/bijux/bijux-iac','repos/bijux/bijux-std'}:
            name=base[len('repos/'):]
            body={'id':1223469411 if name.endswith('iac') else 1212849789,
                  'full_name':name,'default_branch':'main','owner':{'id':222414480}}
        elif base.endswith('/actions/workflows'):body={'total_count':1,'workflows':[{'id':9,'path':'.github/workflows/known.yml','state':'disabled_manually'}]}
        elif base.endswith('/actions/runs'):body={'total_count':0,'workflow_runs':[]}
        elif base.endswith('/actions/policies'):body={'total_count':0,'policies':[]}
        elif base.endswith('/actions/permissions'):body={'enabled':False}
        elif base.endswith('/actions/permissions/workflow'):body={'default_workflow_permissions':'read','can_approve_pull_request_reviews':False}
        elif base.endswith('/installation'):body={'id':7,'permissions':{'contents':'write'}}
        else:body=[]
        pagination={}
        if provider=='gitlab' and isinstance(body,list):
            pagination={'x-total':len(body),'x-total-pages':1,'x-page':1,'x-per-page':100,
                        'x-next-page':None,'x-prev-page':None}
        return {'status':200,'pagination':pagination,'body':copy.deepcopy(body)}


class ReadOnlyPreflightTests(unittest.TestCase):
    def test_repeated_complete_beforeimage_has_no_incidental_project_credentials(self):
        broker=Fixture();reader=Census(broker)
        result=preflight.observe(reader,'bijux/bijux-iac')
        self.assertFalse(result['application_ready'])
        self.assertEqual(result['unavailable'],[])
        self.assertNotIn('credential-marker',json.dumps(result))
        self.assertEqual(result['gitlab']['88950131']['execution']['environment'],'unavailable')
        self.assertFalse(any('88950131/protected_environments' in path for _,path in broker.paths))
        self.assertEqual(result['sources']['bijux/bijux-iac'],dict(github='a'*40,canonical='a'*40,personal='a'*40))

    def test_app_specific_read_does_not_claim_a_complete_installation_population(self):
        broker=Fixture();broker.failure='repos/bijux/bijux-iac/installation'
        result=preflight.observe(Census(broker),'bijux/bijux-iac')
        self.assertEqual(result['github']['installation']['observation'],{'status':'unavailable','http_status':403})
        self.assertFalse(result['github']['installation']['population_authority'])
        self.assertTrue(result['github']['installation']['unknown_app_grants'])
        self.assertEqual(result['unavailable'],[])
        self.assertFalse(result['application_ready'])

    def test_unavailable_event_policy_is_preserved_and_never_treated_as_an_empty_population(self):
        broker=Fixture();broker.failure='repos/bijux/bijux-iac/actions/policies'
        result=preflight.observe(Census(broker),'bijux/bijux-iac')
        self.assertEqual(result['github']['action_policies'],{'status':'unavailable','http_status':403})
        self.assertEqual(result['unavailable'],[])
        self.assertFalse(result['application_ready'])

    def test_required_role_surface_remains_unavailable_and_blocks_packet(self):
        broker=Fixture();broker.failure='repos/bijux/bijux-iac/collaborators'
        result=preflight.observe(Census(broker),'bijux/bijux-iac')
        self.assertEqual(result['unavailable'][0]['status'],403)
        self.assertFalse(result['application_ready'])

    def test_source_ref_and_operator_identity_fail_closed(self):
        for failure in ('repos/bijux/bijux-iac/git/ref/heads/main','user','repos/bijux/bijux-std'):
            broker=Fixture();broker.failure=failure
            with self.subTest(failure=failure),self.assertRaises(ValueError):
                preflight.observe(Census(broker),'bijux/bijux-iac')

    def test_matching_rules_from_distinct_sources_keep_both_identities(self):
        rows=[{'ruleset_id':1,'type':'update'},{'ruleset_id':2,'type':'update'}]
        class Rules:
            def read_response(self,*unused):return {'status':200,'pagination':{},'body':rows}
        result=Census(Rules()).pages('github','repos/bijux/bijux-iac/rules/branches/main',
                                    identity=preflight.effective_identity)
        self.assertEqual(len(result),2)
        with self.assertRaises(ValueError):preflight.effective_identity({'type':'update'})

    def test_changed_census_is_not_a_beforeimage(self):
        broker=Fixture();original=broker.read_response;calls=0
        def changed(provider,path):
            nonlocal calls
            value=original(provider,path)
            if path=='repos/bijux/bijux-iac/actions/permissions':
                calls+=1;value['body']['enabled']=calls>1
            return value
        broker.read_response=changed
        with self.assertRaises(ValueError):preflight.observe(Census(broker),'bijux/bijux-iac')

    def test_native_source_inspection_has_a_final_independent_complete_read(self):
        broker=Fixture();census=Census(broker)
        source={'schema':1,'repository':'bijux/bijux-iac','revision':'a'*40}
        with patch('scripts.governance.transition.github.validation_source.observe',return_value=source) as observe:
            value=preflight.observe(census,'bijux/bijux-iac',validation_source=True)
        self.assertEqual(value['validation_source'],source)
        self.assertEqual(observe.call_args.args,('bijux/bijux-iac','a'*40))
        self.assertLessEqual(census.receipt()['read_invocations'],160)

    def test_source_change_during_inspection_cannot_seal_a_stale_packet(self):
        broker=Fixture()
        def changed(*unused):
            broker.failure='repos/bijux/bijux-iac/git/ref/heads/main';return {'schema':1}
        with patch('scripts.governance.transition.github.validation_source.observe',side_effect=changed),self.assertRaises(ValueError):
            preflight.observe(Census(broker),'bijux/bijux-iac',validation_source=True)
