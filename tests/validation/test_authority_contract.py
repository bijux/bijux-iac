"""Keep producer identity exact across accepted authority contract schemas."""
import copy
import unittest
from unittest.mock import patch
from scripts.validation.github import contracts

class AuthorityContractTests(unittest.TestCase):
    def test_supported_schemas_preserve_exact_owned_contexts(self):
        for schema in (1, 2, 3):
            contexts = ['iac / contracts', 'iac / plan', contracts.GOVERNANCE]
            if schema != 1: contexts.append(contracts.SIGNER)
            value = {'schema': schema, 'workflows': {'infrastructure': {
                'path': contracts.ROOT_PATH, 'owner': contracts.SOURCE['repository'],
                'contexts': contexts, 'events': ['pull_request', 'workflow_dispatch']}},
                'profiles': {'github-qualification': {'candidate_contexts': ['exact-owned-context']}}}
            with patch('scripts.inventory.foundation_transition.contracts', return_value=('a'*40, {'bijux-iac': value})):
                self.assertEqual(contracts.profile()['required_contexts'], ['exact-owned-context'])
                for field, changed in [('contexts', contexts[:-1]), ('owner', 'foreign/repository'), ('path', '.github/workflows/foreign.yml')]:
                    invalid = copy.deepcopy(value); invalid['workflows']['infrastructure'][field] = changed
                    with patch('scripts.inventory.foundation_transition.contracts', return_value=('a'*40, {'bijux-iac': invalid})), self.assertRaises(ValueError):
                        contracts.profile()
                for invalid in (True, 0, 4):
                    with patch('scripts.inventory.foundation_transition.contracts', return_value=('a'*40, {'bijux-iac': {**value, 'schema': invalid}})), self.assertRaises(ValueError):
                        contracts.profile()
