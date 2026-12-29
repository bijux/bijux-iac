"""Report finite controller boundaries without provider bodies or credentials."""
from __future__ import annotations

import copy
import re

from scripts.io.json import strict_json
from scripts.io.source import source_bytes

ERROR_TYPES = {'ValueError', 'HTTPFailure', 'TimeoutError', 'OSError', 'RuntimeError', 'TypeError', 'KeyError'}


def error_type(error):
    name = type(error).__name__
    return name if name in ERROR_TYPES else 'Exception'


PHASES = {'controller-initialization', 'controller-entry', 'app-credential', 'app-actor',
          'source-proof-runtime', 'source-proof', 'candidate-proof', 'registry-runtime', 'lifecycle', 'complete'}
GUARDS = {
    'Existing exact selected App identity and installation are required': 'configured-app-identity',
    'Explicit dispatch App key file is required': 'app-key-file',
    'Declared dispatch installation ID is malformed': 'configured-installation-id',
    'Dispatch App signing failed': 'app-signature',
    'Dispatch App signature is unavailable': 'app-signature',
    'Existing dispatch App identity or exact permissions differ': 'app-identity',
    'Dispatch installation identity or exact permissions differ': 'installation-identity',
    'Dispatch token permissions are unverified': 'selected-token-permissions',
    'Explicit dispatch token is unavailable': 'selected-token-unavailable',
    'Dispatch token expiry is unavailable': 'selected-token-expiry',
    'Dispatch token lifetime is outside its permitted bound': 'selected-token-expiry',
    'Dispatch token must expose exactly one destination repository': 'selected-repository-population',
    'Dispatch token destination readback differs': 'selected-repository-identity',
    'Selected existing App returned another publisher': 'selected-publisher',
    'Selected App actor numeric identity differs': 'app-actor',
    'verification-root output requires an owning physical artifact directory': 'trust-output-directory',
}
REQUESTS = (
    ('GET', r'/app', 'app-identity'),
    ('GET', r'/repos/bijux/bijux-(std|iac)/installation', 'repository-installation'),
    ('POST', r'/app/installations/[1-9][0-9]*/access_tokens', 'mint-selected-token'),
    ('GET', r'/installation/repositories\?per_page=100', 'selected-repositories'),
    ('GET', r'/users/bijux-publication\[bot\]', 'app-actor'),
    ('GET', r'/users/bijux-publication%5Bbot%5D', 'app-actor'),
    ('GET', r'/repos/bijux/bijux-(std|iac)/actions/variables/BIJUX_[A-Z_]+', 'publisher-policy'),
    ('POST', r'/repos/bijux/bijux-(std|iac)/actions/workflows/release-foundation-image.yml/dispatches', 'publisher-dispatch'),
)
OPERATIONS = {row[2] for row in REQUESTS} | {'unclassified'}


def request(method, path, state, status=None):
    operation = next((name for verb, pattern, name in REQUESTS
                      if verb == method and isinstance(path, str) and re.fullmatch(pattern, path)), 'unclassified')
    return {'operation': operation, 'state': state if state in {'started', 'response-verified', 'failed'}
            else 'unavailable', 'status': status if type(status) is int and 100 <= status <= 599 else None}


def failure(error, context=None):
    phase = getattr(context, 'failure_phase', 'controller-initialization')
    previous = getattr(context, 'last_app_request', None)
    observed = None
    if isinstance(previous, dict) and previous.get('operation') in OPERATIONS:
        observed = {'operation': previous['operation'],
                    'state': previous.get('state') if previous.get('state') in
                    {'started', 'response-verified', 'failed'} else 'unavailable',
                    'status': previous.get('status') if type(previous.get('status')) is int
                    and 100 <= previous['status'] <= 599 else None}
    return {'schema_version': 1, 'phase': phase if phase in PHASES else 'controller-initialization',
            'guard': GUARDS.get(str(error), 'unclassified'), 'app_request': observed}


def retain(context, value):
    """Append diagnostics to the actual last state without changing its outcome."""
    journal = getattr(context, 'journal', None)
    if journal is None or not journal.path.exists():
        return False
    previous = strict_json(source_bytes(journal.path))
    if not isinstance(previous, dict) or previous.get('authority') != 'manual-publication-request':
        return False
    retained = copy.deepcopy(previous)
    retained['failure_diagnostics'] = copy.deepcopy(value)
    return journal(retained) is True
