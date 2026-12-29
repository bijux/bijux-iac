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
