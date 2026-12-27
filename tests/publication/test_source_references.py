"""Mixed authority requests retain the actual provider's execution contract."""
import unittest

from scripts.inventory.repositories import load_inventory
from scripts.publication.controller import Request


class SourceReferenceTests(unittest.TestCase):
    def request(self, **fields):
        return Request('preflight', 'bijux-std', 'deploy-docs', 'a' * 40, **fields)

    def test_gitlab_and_github_are_explicit_mutually_exclusive_source_references(self):
        self.request(source_pipeline_id=91).validate(load_inventory())
        self.request(source_run_id=92, source_run_attempt=2).validate(load_inventory())
        for fields in ({}, {'source_run_id': 92}, {'source_run_attempt': 2},
                       {'source_run_id': 92, 'source_run_attempt': 0},
                       {'source_pipeline_id': 91, 'source_run_id': 92, 'source_run_attempt': 2},
                       {'source_pipeline_id': True}, {'source_run_id': True, 'source_run_attempt': 2}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.request(**fields).validate(load_inventory())

    def test_provider_fields_are_bounded_and_default_operation_stays_preflight(self):
        request = Request.from_environment({'PUBLICATION_TARGET_REPOSITORY': 'bijux-std',
            'PUBLICATION_TARGET_WORKFLOW': 'deploy-docs', 'PUBLICATION_TARGET_COMMIT': 'a' * 40,
            'PUBLICATION_TARGET_RUN_ID': '92', 'PUBLICATION_TARGET_RUN_ATTEMPT': '2'})
        self.assertEqual(request.operation, 'preflight')
        self.assertEqual((request.source_run_id, request.source_run_attempt), (92, 2))
        for value in ['0', '01', '-1', '1\n', '١', '1' * 21]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                Request.from_environment({'PUBLICATION_TARGET_RUN_ID': value})

    def test_legacy_product_cannot_borrow_foundation_execution_fields(self):
        with self.assertRaises(ValueError):
            Request('preflight', 'bijux-core', 'release-crates', 'a' * 40, 'v1.2.3',
                    source_run_id=92, source_run_attempt=2).validate(load_inventory())
