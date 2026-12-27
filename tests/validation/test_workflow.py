"""Native root composition retains all five duties and privilege boundaries."""
import unittest
from scripts.validation.github import workflow
from scripts.validation.github.contracts import DUTIES,GOVERNANCE


class WorkflowTests(unittest.TestCase):
    def test_complete_population_and_failed_prerequisites_reach_final_governance(self):
        value=workflow.render('a'*40)
        self.assertEqual(set(value['jobs']),set(DUTIES)|{'governance','origin'})
        self.assertTrue(value['jobs']['governance']['name'].endswith(GOVERNANCE))
        self.assertIn('(always())',value['jobs']['governance']['if'])
        self.assertEqual(set(value['jobs']['governance']['needs']),set(DUTIES))
        self.assertEqual(set(value['jobs']['plan']['needs']),set(DUTIES)-{'plan'})
        self.assertEqual(value['defaults']['run'],{'shell':'bash','working-directory':'tested-source'})
        self.assertEqual(set(value['on']),{'pull_request','workflow_dispatch'})

    def test_workload_has_read_only_token_and_retains_only_sanitized_single_receipt(self):
        value=workflow.render('a'*40)
        self.assertEqual(value['permissions'],{'contents':'read','actions':'read','pull-requests':'read'})
        for key in [*DUTIES,'governance']:
            job=value['jobs'][key];checkout=job['steps'][0]
            self.assertFalse(checkout['with']['persist-credentials'])
            self.assertNotIn('secrets',job);self.assertNotIn('environment',job)
            artifact=job['steps'][-1]
            self.assertEqual(artifact['if'],'${{ always() }}');self.assertTrue(artifact['with']['path'].endswith('/'+key+'.json'))
        self.assertEqual(value['jobs']['origin']['needs'],'governance')
        self.assertNotIn('steps',value['jobs']['origin'])

    def test_owned_dependency_proposal_exceptions_remain_explicit(self):
        value=workflow.render('a'*40)
        for job in value['jobs'].values():
            self.assertIn("dependabot[bot]",job['if']);self.assertIn('automation/dependency-lock-refresh',job['if'])
            self.assertIn('unverified dependency /',job['name'])

    def test_isolated_tested_source_is_distinct_from_native_execution(self):
        value=workflow.render('a'*40,callee_repository='bijux/bijux-iac-qualification',tested_revision='b'*40)
        for key in DUTIES:
            job=value['jobs'][key];self.assertEqual(job['env']['BIJUX_TESTED_SOURCE_REVISION'],'b'*40)
            self.assertFalse(any(key.startswith('GITHUB_') for key in job['env']))
        self.assertEqual(value['jobs']['origin']['with'],{'tested-source-revision':'b'*40})

    def test_unadmitted_signer_and_foundation_source_override_refuse(self):
        for kwargs in [{'callee_repository':'other/namespace'},{'tested_revision':'b'*40}]:
            with self.assertRaises(ValueError):workflow.render('a'*40,**kwargs)
