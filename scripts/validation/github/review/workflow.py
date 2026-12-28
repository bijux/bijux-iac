"""Render checkout-free current review and its separate authenticated origin callee."""
from scripts.inventory.repositories import ROOT
from scripts.standards.ci import load_ci
from scripts.standards.source import commit_id, ordinary
from scripts.validation.github.review.contracts import configuration
from scripts.validation.github.producers import source
from scripts.validation.github.workflow import dependency_projection


def render(callee_revision, *, root=ROOT, mode='production-qualification-only', tested_revision=None):
    commit_id(callee_revision)
    standard = commit_id(ordinary(root / '.github/standards/bijux-std.sha').read_text().strip())
    config = configuration(standard, mode=mode, tested_revision=tested_revision)
    checkout, *_ = load_ci(root)
    body = ordinary(checkout / 'shared/bijux-gh/policy/reviews.py').read_text()
    admission = config['execution']
    guard = "${{ github.repository_id == '" + str(admission['repository_id']) \
        + "' && github.repository_owner_id == '" + str(admission['owner_id']) + "' }}"
    prelude = ('import os\n'
        'if (os.environ.get("GITHUB_REPOSITORY") != ' + repr(admission['repository'])
        + ' or os.environ.get("GITHUB_REPOSITORY_ID") != ' + repr(str(admission['repository_id']))
        + ' or os.environ.get("GITHUB_REPOSITORY_OWNER_ID") != ' + repr(str(admission['owner_id']))
        + '): raise SystemExit("Actual review namespace differs")\n')
    return dependency_projection({'name': 'read-only infrastructure review decision',
        'on': {'pull_request_target': {'types': ['opened', 'reopened', 'synchronize', 'labeled', 'unlabeled', 'ready_for_review']},
               'pull_request_review': {'types': ['submitted', 'edited', 'dismissed']}},
        'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read'},
        'jobs': {'approval': {'name': 'policy / pr approval', 'if': guard, 'runs-on': 'ubuntu-24.04',
            'timeout-minutes': 10, 'permissions': {'contents': 'read', 'pull-requests': 'read'},
            'steps': [{'name': 'Observe complete current review inputs without checkout', 'shell': 'bash',
                'env': {'GH_TOKEN': '${{ github.token }}', 'GH_REPOSITORY': '${{ github.repository }}',
                        'GH_EVENT_NAME': '${{ github.event_name }}'},
                'run': "set -euo pipefail\npython3 -B - <<'BIJUX_NAMESPACE'\n" + prelude
                       + "\nBIJUX_NAMESPACE\npython3 -B - <<'BIJUX_REVIEW'\n" + body + '\nBIJUX_REVIEW\n'}]},
            'origin': {'name': 'review / origin', 'needs': 'approval',
                'uses': admission['repository'] + '/.github/workflows/review-origin.yml@' + callee_revision,
                'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read',
                                'id-token': 'write', 'attestations': 'write'}}}})


def packet(*, root=ROOT, mode='production-qualification-only', tested_revision=None):
    standard = commit_id(ordinary(root / '.github/standards/bijux-std.sha').read_text().strip())
    return source.packet(root, configuration(standard, mode=mode, tested_revision=tested_revision))


def render_origin(packet_bytes): return source.render_origin(packet_bytes, role='review')
