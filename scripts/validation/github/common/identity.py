"""Bind one owned policy projection to GitHub's exact skipped-job serialization."""
import hashlib
from scripts.standards.source import require

# Skipped jobs expose an unevaluated canonical expression. Keep its reviewed
# provider serialization paired with the exact owning source projection. A
# changed source or provider representation requires fresh qualification.
PROJECTED_POLICY_NAME = "${{ (github.event.pull_request.user.login == 'dependabot[bot]' || (github.event.pull_request.user.login == 'github-actions[bot]' && github.event.pull_request.head.ref == 'automation/dependency-lock-refresh')) && 'unverified dependency / ' || '' }}policy / github"
SKIPPED_POLICY_NAME = "${{ (((((github.event.pull_request.user.login == 'dependabot[bot]') || (((github.event.pull_request.user.login == 'github-actions[bot]') && (github.event.pull_request.head.ref == 'automation/dependency-lock-refresh'))))) && 'unverified dependency / ') || '') }}policy / github"


def binding():
    return {'projected_name_sha256': hashlib.sha256(PROJECTED_POLICY_NAME.encode()).hexdigest(),
            'skipped_name_sha256': hashlib.sha256(SKIPPED_POLICY_NAME.encode()).hexdigest()}


def require_projection(value):
    require(value == PROJECTED_POLICY_NAME, 'Accepted common dependency naming projection changed')
    return value
