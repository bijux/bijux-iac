"""Accepted source scope retains authored events without trusting check labels."""
import unittest

from scripts.github.workflow_sources import accepted_workflow_scope, require_accepted_producer_source
from tests.github.workflow_fixtures import producer_source, workflow_directory

MAIN = 'a' * 40
HEAD = 'b' * 40
ENTRY = {'workflow_allowlist': ['github-policy', 'pr-approval-policy'],
         'workflow_wrappers': {'verify': {'name': 'repo / verify'}},
         'additional_required_status_checks': [{'context': 'verification-ready', 'workflow': 'repo / verify'}]}
PR = {'number': 1, 'base': {'sha': 'd' * 40, 'ref': 'main', 'repo': {'id': 1200062971}}, 'head': {'sha': HEAD, 'ref': 'feature', 'repo': {'id': 1200062971, 'full_name': 'bijux/bijux-canon'}}}


class WorkflowSourceTests(unittest.TestCase):
    def test_declared_paths_and_implicit_standard_workflow_preserve_blob_identity(self):
        scope = accepted_workflow_scope(ENTRY, workflow_directory(), existing_events=False)
        self.assertEqual(scope['paths'], {'.github/workflows/' + name + '.yml': 'e' * 40
            for name in ('bijux-std', 'github-policy', 'pr-approval-policy', 'verify')})
        self.assertEqual(scope['selectors'], {'verification-ready': 'repo / verify'})

    def test_authored_source_remains_eligible_only_for_existing_events(self):
        directory = workflow_directory() + [{'type': 'file', 'path': '.github/workflows/authored.yml', 'sha': 'd' * 40}]
        for existing_events in (False, True):
            with self.subTest(existing_events=existing_events):
                scope = accepted_workflow_scope(ENTRY, directory, existing_events=existing_events)
                check = {'name': 'std / report', 'producer': producer_source('std / report', MAIN, main=MAIN)}
                check['producer'].update(workflow_path='.github/workflows/authored.yml', workflow_blob_sha='d' * 40)
                if existing_events:
                    for event in ('push', 'schedule', 'workflow_dispatch'):
                        check['producer']['event'] = event
                        require_accepted_producer_source('bijux-canon', check, scope, PR, main_source=True)
                else:
                    with self.assertRaises(ValueError):
                        require_accepted_producer_source('bijux-canon', check, scope, PR, main_source=True)

    def test_unknown_incomplete_duplicate_or_excessive_source_directory_is_nonaccepting(self):
        valid = workflow_directory()
        for directory in (None, {}, [None], valid + [valid[0]],
                          [{'type': 'file', 'path': '.github/workflows/a.yml', 'sha': None}],
                          [{'type': 'file', 'path': '.github/workflows/../other.yml', 'sha': 'e' * 40}],
                          valid * 250):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                accepted_workflow_scope(ENTRY, directory, existing_events=True)

    def test_explicit_empty_source_never_qualifies_a_workflow(self):
        scope = accepted_workflow_scope(ENTRY, [], existing_events=True)
        check = {'name': 'std / report', 'producer': producer_source('std / report', MAIN, main=MAIN)}
        with self.assertRaises(ValueError):
            require_accepted_producer_source('bijux-canon', check, scope, PR, main_source=True)

    def test_malformed_declarations_and_conflicting_selectors_are_nonaccepting(self):
        for change in ({'workflow_allowlist': None}, {'workflow_allowlist': [True]},
                       {'workflow_allowlist': ['github-policy', 'github-policy']},
                       {'workflow_wrappers': {'verify': None}},
                       {'workflow_wrappers': {'../other': {}}},
                       {'additional_required_status_checks': {}},
                       {'additional_required_status_checks': [{'context': 'std / report'}]},
                       {'additional_required_status_checks': ENTRY['additional_required_status_checks'] * 2}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                accepted_workflow_scope({**ENTRY, **change}, workflow_directory(), existing_events=False)

    def test_boolean_pull_request_association_is_not_the_integer_pr_identity(self):
        scope = accepted_workflow_scope(ENTRY, workflow_directory(), existing_events=False)
        check = {'name': 'std / report', 'producer': producer_source('std / report', HEAD, main=MAIN)}
        check['producer']['pull_requests'] = [True]
        with self.assertRaises(ValueError):
            require_accepted_producer_source('bijux-canon', check, scope, PR, main_source=False)
