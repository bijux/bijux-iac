"""Render inert manual checks for real branch-policy probes, never production proof."""
from __future__ import annotations

from scripts.governance.transition.isolated import contracts

CANDIDATE_BRANCH = contracts.BRANCH + '-candidate'


def program(*, probe=False):
    value = '''import json,os,re,sys
from pathlib import Path
allowed=QUAL_IDENTITIES
repository=os.environ.get('GITHUB_REPOSITORY')
assert repository in allowed and os.environ.get('GITHUB_ACTIONS')=='true' and not os.environ.get('GITLAB_CI')
assert os.environ.get('GITHUB_REPOSITORY_ID')==str(allowed[repository])
assert os.environ.get('GITHUB_REPOSITORY_OWNER_ID')=='222414480'
assert os.environ.get('GITHUB_ACTOR_ID')=='222414480'
assert os.environ.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
ref=os.environ.get('GITHUB_REF');assert ref in EXECUTION_REFS
sha=os.environ.get('GITHUB_SHA','');assert re.fullmatch('[a-f0-9]{40}',sha)
assert os.environ.get('GITHUB_WORKFLOW_REF')==repository+'/.github/workflows/authority-rehearsal.yml@'+ref
assert os.environ.get('GITHUB_WORKFLOW_SHA')==sha
path=Path(os.environ['GITHUB_EVENT_PATH']);assert path.is_file() and not path.is_symlink() and path.stat().st_size<=2097152
def pairs(rows):
 value={}
 for key,item in rows:
  assert key not in value;value[key]=item
 return value
event=json.loads(path.read_bytes(),object_pairs_hook=pairs)
assert event['repository']['id']==allowed[repository] and type(event['repository']['id']) is int
assert event['repository']['full_name']==repository and event['repository']['owner']['id']==222414480
assert event['sender']['id']==222414480 and event['ref']==ref
inputs=event['inputs'];assert set(inputs)=={'expected_commit','expected_repository_id','expected_owner_id','context','outcome'}
assert all(isinstance(item,str) for item in inputs.values())
assert inputs['expected_commit']==sha and inputs['expected_repository_id']==str(allowed[repository])
assert inputs['expected_owner_id']=='222414480'
assert inputs['context'] in PROBE_CONTEXTS and inputs['outcome'] in {'pass','fail','skip'}
print(json.dumps({'scope':'isolated-rehearsal','repository':repository,'tested_commit':sha,'ref':ref,
 'context':inputs['context'],'outcome':inputs['outcome'],'production_authority':False},sort_keys=True))
'''.replace('QUAL_IDENTITIES', repr(contracts.TARGETS)).replace(
        'EXECUTION_REFS', repr((contracts.REF, 'refs/heads/' + CANDIDATE_BRANCH))).replace(
        'PROBE_CONTEXTS', repr((contracts.LEGACY, contracts.NATIVE, contracts.UNRELATED)))
    if probe:
        value += "if inputs['outcome']!='pass': raise SystemExit(1)\n"
    return value


def render():
    """The caller must source-deliver and independently inspect this exact root first."""
    inputs = {name: {'required': True, 'type': 'string'}
              for name in ('expected_commit', 'expected_repository_id', 'expected_owner_id')}
    inputs['context'] = {'required': True, 'type': 'choice',
                         'options': [contracts.LEGACY, contracts.NATIVE, contracts.UNRELATED]}
    inputs['outcome'] = {'required': True, 'type': 'choice', 'options': ['pass', 'fail', 'skip']}
    def step(probe=False):
        return {'name': 'Validate actual inert execution' if not probe else 'Exercise selected inert outcome',
                'shell': 'bash', 'run': "set -euo pipefail\npython3 -B - <<'BIJUX_REHEARSAL'\n"
                + program(probe=probe) + 'BIJUX_REHEARSAL\n'}
    return {'name': 'isolated branch admission checks', 'on': {'workflow_dispatch': {'inputs': inputs}},
            'permissions': {}, 'jobs': {
                'admission': {'name': contracts.ADMISSION, 'runs-on': 'ubuntu-24.04',
                              'timeout-minutes': 3, 'permissions': {}, 'steps': [step()]},
                'probe': {'name': '${{ inputs.context }}', 'needs': 'admission',
                          'if': "${{ needs.admission.result == 'success' && inputs.outcome != 'skip' }}",
                          'runs-on': 'ubuntu-24.04', 'timeout-minutes': 3, 'permissions': {},
                          'steps': [step(probe=True)]}}}
