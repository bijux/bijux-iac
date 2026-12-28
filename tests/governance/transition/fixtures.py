"""Synthetic provider images derived from the repository-owned policy schema."""
import copy
from scripts.inventory.authority_governance import load_governance


def admission_rows():
    result=[]
    for owned in load_governance()['repositories']:
        github=owned['github_mirror'];repository='bijux/'+owned['name']
        common={'source':repository,'source_type':'Repository','target':'branch',
                'enforcement':'active','conditions':{'ref_name':{'include':['~DEFAULT_BRANCH'],'exclude':[]}},
                'created_at':'2026-01-01T00:00:00Z','updated_at':'2026-01-01T00:00:00Z'}
        before={**copy.deepcopy(common),'id':github['admission_ruleset_id'],'name':'main-branch-protection',
                'bypass_actors':copy.deepcopy(github['admission_bypass']),
                'rules':[{'type':'update'},
                         {'type':'pull_request','parameters':copy.deepcopy(github['pull_request_parameters'])},
                         {'type':'required_status_checks','parameters':{'required_status_checks':[copy.deepcopy(github['required_check'])],
                          'strict_required_status_checks_policy':True,'do_not_enforce_on_create':False}}]}
        history={**copy.deepcopy(common),'id':github['history_ruleset_id'],'name':'retained-history',
                 'bypass_actors':[],'rules':[{'type':'deletion'},{'type':'non_fast_forward'}]}
        result.append({'repository':repository,'observed_before':before,'history_guard_before':history})
    return result
