"""Publisher refusals expose finite categories, never raw errors."""
import unittest

from scripts.publication.diagnostics import publisher_guard
from tests.publication.test_controller import Dependencies, NativeRequestTests, SOURCE
from scripts.publication.controller import PublicationFailure, Request


class PublisherDiagnosticsTests(unittest.TestCase):
    def test_known_fixed_and_missing_checks_are_categorized(self):
        self.assertEqual(publisher_guard(ValueError('accepted main must have one exact merged human pull request')),
                         'accepted-pull-required')
        self.assertEqual(publisher_guard(ValueError("unhealthy or missing exact-commit checks: ['policy / pr approval']")),
                         'required-checks-unhealthy')

    def test_unknown_or_non_value_errors_expose_no_details(self):
        self.assertIsNone(publisher_guard(ValueError('unrecognized sensitive input')))
        self.assertIsNone(publisher_guard(RuntimeError('accepted main must have one exact merged human pull request')))

    def test_real_preflight_retains_only_the_safe_category(self):
        helper = NativeRequestTests()
        for message, expected in [('unhealthy or missing exact-commit checks: private detail', 'required-checks-unhealthy'),
                                  ('private input', None)]:
            with self.subTest(message=message):
                deps = Dependencies()
                def refuse(*args):
                    raise ValueError(message)
                deps.admit = refuse
                with self.assertRaises(PublicationFailure) as caught:
                    helper.run_request(Request('preflight', 'bijux-core', 'deploy-docs', SOURCE), deps)
                receipt = caught.exception.receipt
                self.assertEqual(receipt.get('failed_guard'), expected)
                self.assertEqual(receipt['failed_stage'], 'publisher-admission')
                self.assertFalse(receipt['remote_writes'])
                self.assertNotIn(message, repr(receipt))
