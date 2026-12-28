"""Render the owned read-only common root and checkout-free origin callee."""
import copy
import json

from scripts.inventory.repositories import ROOT
from scripts.standards.source import commit_id, ordinary
from scripts.standards.runtime import BASE_IMAGE
from scripts.validation.github.common.contracts import configuration
from scripts.validation.github.producers import source
from scripts.validation.github.workflow import CHECKOUT, dependency_projection


def render(callee_revision, *, root=ROOT, mode='production-qualification-only', tested_revision=None):
    commit_id(callee_revision)
    standard = commit_id(ordinary(root / '.github/standards/bijux-std.sha').read_text().strip())
    config = configuration(standard, mode=mode, tested_revision=tested_revision)
    admission = config['execution']; tested = tested_revision or '${{ github.sha }}'
    condition = "${{ github.repository_id == '" + str(admission['repository_id']) \
        + "' && github.repository_owner_id == '" + str(admission['owner_id']) + "' }}"
    standard_job = {'name': 'std / standard', 'if': condition, 'runs-on': 'ubuntu-24.04',
        'container': {'image': BASE_IMAGE}, 'timeout-minutes': 20,
        'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read'},
        'defaults': {'run': {'shell': 'bash', 'working-directory': 'tested-source'}},
        'env': {'BIJUX_TESTED_SOURCE_REVISION': tested, 'BIJUX_NATIVE_READ_TOKEN': '${{ github.token }}',
                'BIJUX_PRODUCER_CONFIG': json.dumps(config, sort_keys=True, separators=(',', ':')),
                'BIJUX_REPOSITORY_PATH_BIJUX_IAC': '${{ github.workspace }}/tested-source',
                'PYTHONDONTWRITEBYTECODE': '1'},
        'steps': [{'name': 'Checkout exact tested infrastructure source', 'uses': CHECKOUT,
                   'with': {'repository': 'bijux/bijux-iac', 'ref': tested, 'path': 'tested-source',
                            'fetch-depth': 0, 'persist-credentials': False}},
                  {'name': 'Admit physical checkout and verified runtime',
                   'run': 'python3 -B -m scripts.validation.github.cli setup'},
                  {'name': 'Run complete owned common standards',
                   'run': 'python3 -B -m scripts.validation.github.common.cli standard'}]}
    policy = copy.deepcopy(standard_job); policy['name'] = 'policy / github'
    policy['if'] = condition[:-3] + " && github.event_name == 'pull_request' }}"
    policy['steps'][-1] = {'name': 'Run actual source-owned structural PR policy',
                           'run': 'python3 -B -m scripts.validation.github.common.cli policy'}
    report = {'name': 'std / report', 'if': '${{ always() }}', 'needs': ['standard', 'policy'],
        'runs-on': 'ubuntu-24.04', 'timeout-minutes': 20, 'permissions': {'contents': 'read'},
        'steps': [{'name': 'Require actual complete applicable common results', 'shell': 'bash',
            'env': {'STANDARD_RESULT': '${{ needs.standard.result }}', 'POLICY_RESULT': '${{ needs.policy.result }}'},
            'run': 'set -euo pipefail\ntest "$STANDARD_RESULT" = success\n'
                   'if [[ "$GITHUB_EVENT_NAME" == workflow_dispatch ]]; then test "$POLICY_RESULT" = skipped; '
                   'else test "$POLICY_RESULT" = success; fi\n'}]}
    origin = {'name': 'common / origin', 'needs': ['standard', 'policy', 'report'],
        'if': "${{ always() && needs.standard.result == 'success' && needs.report.result == 'success' && "
              "(needs.policy.result == 'success' || (github.event_name == 'workflow_dispatch' && needs.policy.result == 'skipped')) }}",
        'uses': admission['repository'] + '/.github/workflows/common-origin.yml@' + callee_revision,
        'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read',
                        'id-token': 'write', 'attestations': 'write'},
        'with': {'tested-source-revision': tested}}
    value = dependency_projection({'name': 'read-only infrastructure common verification',
        'on': {'pull_request': {'branches': ['main']}, 'workflow_dispatch': {}},
        'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read'},
        'jobs': {'standard': standard_job, 'policy': policy, 'report': report, 'origin': origin}})
    # GitHub retains an unevaluated dynamic name for an inapplicable job.
    # Keep its physical policy identity literal while preserving every event
    # and authored-proposal condition; PR collection still requires success.
    value['jobs']['policy']['name'] = 'policy / github'
    return value


def packet(*, root=ROOT, mode='production-qualification-only', tested_revision=None):
    standard = commit_id(ordinary(root / '.github/standards/bijux-std.sha').read_text().strip())
    return source.packet(root, configuration(standard, mode=mode, tested_revision=tested_revision))


def render_origin(packet_bytes): return source.render_origin(packet_bytes, role='common')
