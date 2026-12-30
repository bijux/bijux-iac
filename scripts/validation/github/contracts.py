"""Source-owned infrastructure duties and isolated execution identities."""
from __future__ import annotations
from scripts.standards.source import require

SOURCE = {'repository':'bijux/bijux-iac','repository_id':1223469411,'owner_id':222414480}
ROOT_PATH = '.github/workflows/github-governance-plan.yml'
ADMISSIONS = {'bijux/bijux-iac':(1223469411,'foundation-validation-only'),
              'bijux/bijux-iac-qualification':(1513781654,'isolated-qualification-only')}
DUTIES = {'contracts':'iac / contracts', 'terraform-format':'iac / terraform format',
          'terraform-validate':'iac / terraform validation', 'standards':'iac / pinned standards',
          'plan':'iac / plan'}
COMMANDS={'contracts':[['make','contract-tests']], 'terraform-format':[['make','terraform-format-check']],
          'terraform-validate':[['make','terraform-validate']], 'standards':[['make','bijux-std-checks']],
          'plan':[['python3','-B','-m','scripts.execution.application','plan']]}
GOVERNANCE = 'iac / governance'
SIGNER = 'iac / origin / execution origin'
PUBLIC_READ_AUTHENTICATION = 'native-job-token-public-read'
OWNERS = {name:{'frontend':False,'timeout_seconds':1200} for name in [*DUTIES.values(),GOVERNANCE]}

# Explicit source-bound transition: no replacement product identity is admitted.
ORIGINAL_PLAN_SCOPE = ('bijux-atlas', 'bijux-canon', 'bijux-core', 'bijux-genomics', 'bijux-gnss',
    'bijux-masterclass', 'bijux-ontology', 'bijux-phylogenetics', 'bijux-pollenomics',
    'bijux-proteomics', 'bijux-ro-crate-node', 'bijux.github.io')
STANDALONE_PLAN_SCOPE = tuple(name for name in ORIGINAL_PLAN_SCOPE if name != 'bijux-ro-crate-node')
SCOPE_TRANSITIONS = (
    {'standard': 'b6a0dfb854dbd2ca058ecc9f6ea05322afb6c835',
     'inventory_sha256': 'a48e21e3ffdf12e62c2e338f96420073676f0dc6dab40ff75b32f2db15febc0a',
     'standard_pin_sha256': 'f06665268c6de96dcc773b229463195c85e1b0330189b65296b6ac0020a63f73',
     'plan_scope': list(ORIGINAL_PLAN_SCOPE)},
    {'standard': '29f34aa70f2c8500127cd5b3e27f457f651e0530',
     'inventory_sha256': '58df62334fc6cd862491f26da061dfc86369650d91d9cdcbf4edc28c8d53e59a',
     'standard_pin_sha256': 'cf6bf448c3190242d60302f66d7f2c045bf154b0446bb7a08bde893c24af01ea',
     'plan_scope': list(STANDALONE_PLAN_SCOPE)},
    {'standard': '86ab3958f2a10bde9f8dcddaf7045247f811cd8e',
     'inventory_sha256': '58df62334fc6cd862491f26da061dfc86369650d91d9cdcbf4edc28c8d53e59a',
     'standard_pin_sha256': 'e3b98e62c6e6d6222fcd5314073e3d4ad2106b2e3aff1901a71227099e977cea',
     'plan_scope': list(STANDALONE_PLAN_SCOPE)},
)


def profile():
    from scripts.inventory.foundation_transition import contracts
    pin, owned = contracts();source = owned['bijux-iac'];declaration = source['workflows']['infrastructure']
    expected=['iac / contracts','iac / plan',GOVERNANCE]
    if source['schema'] in {2,3}:expected.append(SIGNER)
    require(type(source['schema']) is int and source['schema'] in {1,2,3} and declaration['path'] == ROOT_PATH
        and declaration['owner'] == SOURCE['repository'] and declaration['contexts'] == expected,
        'Accepted infrastructure producer declaration differs')
    return {'standard':pin,'events':declaration['events'],
            'required_contexts':source['profiles']['github-qualification']['candidate_contexts']}
